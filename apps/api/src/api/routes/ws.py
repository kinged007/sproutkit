from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.types import ASGIApp, Receive, Scope, Send

from src.api.deps import authenticate_websocket_token
from src.db.session import SessionFactory
from src.realtime import manager as realtime

logger = logging.getLogger(__name__)

router = APIRouter(tags=["realtime"])

AUTH_TIMEOUT_SECONDS = 10.0
CLOSE_POLICY_VIOLATION = 4401
# Longer than the 10 s for which uvicorn keeps reading after it sends a close.
CLOSE_ABORT_SECONDS = 15.0
TRANSPORT_SCOPE_KEY = "sproutkit.transport"


class WebSocketTransportMiddleware:
    """Record the server's transport for each WebSocket connection.

    ASGI has no way to abort a connection, and closing one waits until the
    client has read everything buffered for it. Must be the outermost
    middleware: only there is `send` still the server protocol's own method.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "websocket":
            protocol = getattr(send, "__self__", None)
            scope[TRANSPORT_SCOPE_KEY] = getattr(protocol, "transport", None)
        await self.app(scope, receive, send)


async def _send(sending: Awaitable[None]) -> None:
    """A send waits for the client to read, so the endpoint itself must not wait without limit."""
    async with asyncio.timeout(realtime.SEND_TIMEOUT_SECONDS):
        await sending


async def _reject(websocket: WebSocket, reason: str) -> None:
    await _send(websocket.close(code=CLOSE_POLICY_VIOLATION, reason=reason))


async def _authenticate(websocket: WebSocket):
    """Complete the auth handshake: the first frame must carry the token.

    The access token travels as a message instead of a query parameter so it
    never lands in proxy or access logs. The DB session is created and closed
    here — never held for the socket's lifetime. On failure the socket is
    closed with a policy-violation code and None is returned.
    """
    await websocket.accept()
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), timeout=AUTH_TIMEOUT_SECONDS)
    except (TimeoutError, WebSocketDisconnect):
        await _reject(websocket, "auth timeout")
        return None
    try:
        frame = json.loads(raw)
    except ValueError:
        frame = {}
    token = frame.get("token") if frame.get("type") == "auth" else None
    async with SessionFactory() as db:
        user = await authenticate_websocket_token(db, token)
    if user is None:
        await _reject(websocket, "invalid token")
        return None
    return user


async def _answer_pings(websocket: WebSocket) -> None:
    """Read client frames until the client disconnects."""
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                frame = json.loads(raw)
            except ValueError:
                continue
            if frame.get("type") == "ping":
                # No time limit: a large event may still be downloading. The
                # sender and the watcher end a connection that stalls.
                await websocket.send_json({"event": "pong"})
    except WebSocketDisconnect:
        pass


async def _wait_until_closing(transport: asyncio.Transport) -> None:
    """Return once the server itself closes the connection (keepalive timeout)."""
    while not transport.is_closing():  # noqa: ASYNC110 - no event to wait on
        await asyncio.sleep(realtime.SEND_TIMEOUT_SECONDS)


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Realtime gateway.

    Handshake: client sends `{"type": "auth", "token": "..."}` as its first
    frame; the server replies `{"event": "connected", ...}` and then pushes
    realtime events. While open, the client pings every ~25s and the server
    answers `{"event": "pong"}` — regular traffic in both directions keeps
    idle connections from being dropped by intermediaries (e.g. nginx's
    default 60s proxy read timeout).
    """
    transport = websocket.scope.get(TRANSPORT_SCOPE_KEY)
    if transport is None:
        logger.warning("ws transport unavailable, stalled connections cannot be released")
    try:
        user = await _authenticate(websocket)
        if user is not None:
            await _serve(websocket, user.id, transport)
    except TimeoutError:
        logger.warning("ws timed out, dropping connection", exc_info=True)
    finally:
        # A close completes only once the client has read everything, and the
        # server answers pings until then, so data can pile up even after this
        # point. Aborting a connection that has closed does nothing. An immediate
        # abort would cut off a normal close that is still being written.
        if transport is not None:
            asyncio.get_running_loop().call_later(CLOSE_ABORT_SECONDS, transport.abort)


async def _serve(websocket: WebSocket, user_id: str, transport: asyncio.Transport | None) -> None:
    """Push events and answer pings until either side gives up."""
    manager = websocket.app.state.container.connection_manager
    sender = await manager.connect(user_id, websocket)
    reader: asyncio.Task[None] | None = None
    watcher: asyncio.Task[None] | None = None
    try:
        await _send(websocket.send_json({"event": "connected", "data": {"user_id": user_id}}))
        reader = asyncio.create_task(_answer_pings(websocket))
        tasks = {reader, sender}
        if transport is not None:
            watcher = asyncio.create_task(_wait_until_closing(transport))
            tasks.add(watcher)
        # The sender finishes first when the client stopped reading. Returning
        # then ends the connection; a close frame could not be sent anyway.
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if reader.done():
            reader.result()
    finally:
        for task in (reader, watcher):
            if task is not None:
                task.cancel()
        if transport is not None and sender.done():
            transport.abort()
        await manager.disconnect(user_id, websocket)
