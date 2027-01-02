"""Live WebSocket sessions: a client that stops reading affects only itself."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import gc
import json
import socket
import weakref
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
import uvicorn
import websockets
from fastapi import WebSocketDisconnect

from src.api.routes import ws as ws_route
from src.main import app
from src.realtime import manager as manager_module
from src.realtime.manager import ConnectionManager


class FakeSocket:
    """A client that reads everything, or nothing once `stalled` is set."""

    def __init__(self, *, stalled: bool = False) -> None:
        self.stalled = stalled
        self.scope: dict = {}
        self.sent: list[dict] = []
        self.incoming: asyncio.Queue[str | None] = asyncio.Queue()

    async def send_json(self, message: dict) -> None:
        if self.stalled:
            await asyncio.Event().wait()
        self.sent.append(message)

    async def receive_text(self) -> str:
        frame = await self.incoming.get()
        if frame is None:
            raise WebSocketDisconnect()
        return frame


async def _until(condition) -> None:
    async with asyncio.timeout(5):
        while not condition():  # noqa: ASYNC110
            await asyncio.sleep(0.005)


async def test_stalled_client_does_not_delay_others(monkeypatch):
    monkeypatch.setattr(manager_module, "SEND_TIMEOUT_SECONDS", 0.2)
    manager = ConnectionManager()
    stalled, healthy = FakeSocket(stalled=True), FakeSocket()
    stalled_sender = await manager.connect("stalled", stalled)
    healthy_sender = await manager.connect("healthy", healthy)

    async with asyncio.timeout(0.15):
        for n in range(20):
            await manager.push("stalled", {"n": n})
            await manager.push_many(["stalled", "healthy"], {"n": n}, event="message.created")
        await _until(lambda: len(healthy.sent) == 20)
    assert [m["data"]["n"] for m in healthy.sent] == list(range(20))

    await _until(stalled_sender.done)
    assert not healthy_sender.done()
    await manager.disconnect("stalled", stalled)
    await manager.disconnect("healthy", healthy)
    assert manager.active_sessions() == 0
    await _until(healthy_sender.done)


async def test_burst_does_not_drop_a_client_that_keeps_up():
    manager = ConnectionManager()
    socket = FakeSocket()
    sender = await manager.connect("user", socket)
    burst = manager_module.MAX_QUEUED_EVENTS + 500
    for n in range(burst):
        if n % 2:
            await manager.push("user", {"n": n})
        else:
            await manager.push_many(["user"], {"n": n})
    await _until(lambda: len(socket.sent) == burst or sender.done())
    assert [m["data"]["n"] for m in socket.sent] == list(range(burst))
    await manager.disconnect("user", socket)


async def test_client_too_far_behind_is_dropped(monkeypatch):
    monkeypatch.setattr(manager_module, "MAX_QUEUED_EVENTS", 3)
    manager = ConnectionManager()
    socket = FakeSocket(stalled=True)
    sender = await manager.connect("user", socket)
    for n in range(10):
        await manager.push("user", {"n": n})
    await _until(sender.done)
    await manager.disconnect("user", socket)


@pytest.fixture
def endpoint(monkeypatch):
    manager = ConnectionManager()

    async def authenticate(_websocket):
        return SimpleNamespace(id="user")

    monkeypatch.setattr(ws_route, "_authenticate", authenticate)

    def start(socket: FakeSocket) -> asyncio.Task:
        container = SimpleNamespace(connection_manager=manager)
        socket.app = SimpleNamespace(state=SimpleNamespace(container=container))
        return asyncio.create_task(ws_route.websocket_endpoint(socket))

    return manager, start


async def test_endpoint_answers_pings_and_ends_on_disconnect(endpoint):
    manager, start = endpoint
    socket = FakeSocket()
    task = start(socket)
    socket.incoming.put_nowait("not json")
    socket.incoming.put_nowait(json.dumps({"type": "ping"}))
    await _until(lambda: len(socket.sent) == 2)
    assert [m["event"] for m in socket.sent] == ["connected", "pong"]
    assert manager.active_sessions() == 1

    socket.incoming.put_nowait(None)
    await asyncio.wait_for(task, timeout=5)
    assert manager.active_sessions() == 0


async def test_endpoint_ends_when_the_client_stops_reading(endpoint, monkeypatch):
    monkeypatch.setattr(manager_module, "SEND_TIMEOUT_SECONDS", 0.05)
    manager, start = endpoint
    socket = FakeSocket()
    task = start(socket)
    await _until(lambda: len(socket.sent) == 1)
    socket.stalled = True
    await manager.push("user", {})
    await asyncio.wait_for(task, timeout=5)
    assert manager.active_sessions() == 0


HANDSHAKE = (
    b"GET /api/v1/ws HTTP/1.1\r\nHost: test\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
    b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n\r\n"
)


def _frame(opcode: int, payload: bytes) -> bytes:
    """A client frame masked with zeros, which leaves the payload unchanged."""
    return bytes([0x80 | opcode, 0x80 | len(payload), 0, 0, 0, 0]) + payload


# The server answers every ping even when the client reads nothing.
PING_FLOOD = _frame(0x9, b"x" * 125) * 70_000


@asynccontextmanager
async def _serving(monkeypatch, *, keepalive: float | None = None):
    """The real application under uvicorn, with authentication stubbed."""

    async def authenticate(_db, token):
        return SimpleNamespace(id="user") if token == "good" else None

    monkeypatch.setattr(ws_route, "authenticate_websocket_token", authenticate)
    monkeypatch.setattr(manager_module, "SEND_TIMEOUT_SECONDS", 0.3)
    monkeypatch.setattr(ws_route, "CLOSE_ABORT_SECONDS", 2.0)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            port=0,
            lifespan="off",
            log_level="critical",
            ws_ping_interval=keepalive,
            ws_ping_timeout=keepalive,
        )
    )
    serving = asyncio.create_task(server.serve())
    try:
        await _until(lambda: server.started)
        yield server, server.servers[0].sockets[0].getsockname()[1]
    finally:
        server.force_exit = True
        server.should_exit = True
        await serving


async def _released(server, tasks_before: set[asyncio.Task]) -> None:
    async with asyncio.timeout(60):
        while server.server_state.connections or asyncio.all_tasks() - tasks_before:  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    assert app.state.container.connection_manager.active_sessions() == 0


@asynccontextmanager
async def _deaf_client(port: int):
    """A TCP client that sends what it is told to and reads nothing."""
    client = socket.socket()
    client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    client.setblocking(False)
    try:
        loop = asyncio.get_running_loop()
        await loop.sock_connect(client, ("127.0.0.1", port))
        await loop.sock_sendall(client, HANDSHAKE)
        response = b""
        # uvicorn ignores frames that arrive together with the handshake.
        while not response.endswith(b"\r\n\r\n"):
            response += await loop.sock_recv(client, 1)
        send = functools.partial(loop.sock_sendall, client)
        send.receive = functools.partial(loop.sock_recv, client)
        yield send
    finally:
        client.close()


@pytest.mark.parametrize(
    ("events", "keepalive", "ping"),
    [
        # The second send blocks, so the send timeout drops the session.
        (2, None, False),
        # One send fits in the buffer; only the server's keepalive notices.
        (1, 0.5, False),
        # The same while the pong waits behind the event.
        (1, 0.5, True),
    ],
)
async def test_connection_of_a_client_that_stops_reading_is_released(
    monkeypatch, events, keepalive, ping
):
    manager = app.state.container.connection_manager
    async with _serving(monkeypatch, keepalive=keepalive) as (server, port):
        tasks_before = asyncio.all_tasks()
        async with _deaf_client(port) as send:
            await send(_frame(0x1, b'{"type": "auth", "token": "good"}'))
            await _until(lambda: manager.active_sessions() == 1)
            for _ in range(events):
                await manager.push("user", {"body": "x" * 8_000_000})
            if ping:
                await send(_frame(0x1, b'{"type": "ping"}'))
            await _released(server, tasks_before)


@pytest.mark.parametrize(
    "token",
    ["good", "bad", None],
    ids=["blocks-the-connected-send", "blocks-the-rejection", "blocks-the-auth-timeout"],
)
async def test_ping_flood_from_a_client_that_reads_nothing_is_released(monkeypatch, token):
    monkeypatch.setattr(ws_route, "AUTH_TIMEOUT_SECONDS", 60.0 if token else 1.0)
    async with _serving(monkeypatch) as (server, port):
        tasks_before = asyncio.all_tasks()
        async with _deaf_client(port) as send:
            # The server may drop the connection while the client is still sending.
            with contextlib.suppress(OSError):
                await send(PING_FLOOD)
                if token:
                    await send(_frame(0x1, json.dumps({"type": "auth", "token": token}).encode()))
            await _released(server, tasks_before)


@pytest.mark.parametrize("token", ["bad", None], ids=["invalid-token", "auth-timeout"])
async def test_ping_flood_after_the_rejection_is_released(monkeypatch, token):
    monkeypatch.setattr(ws_route, "AUTH_TIMEOUT_SECONDS", 60.0 if token else 0.3)
    async with _serving(monkeypatch) as (server, port):
        tasks_before = asyncio.all_tasks()
        async with _deaf_client(port) as send:
            if token:
                await send(_frame(0x1, json.dumps({"type": "auth", "token": token}).encode()))
            # The endpoint has returned, and the server is waiting for the close reply.
            await _until(lambda: not server.server_state.tasks)
            assert server.server_state.connections
            with contextlib.suppress(OSError):
                await send(PING_FLOOD)
            await _released(server, tasks_before)


async def test_endpoint_leaves_an_unfinished_close_to_the_server(monkeypatch):
    """uvloop still counts the close frame as unsent when the endpoint returns."""
    aborted = asyncio.Event()
    transport = SimpleNamespace(get_write_buffer_size=lambda: 17, abort=aborted.set)

    async def reject(_websocket):
        return None

    monkeypatch.setattr(ws_route, "_authenticate", reject)
    monkeypatch.setattr(ws_route, "CLOSE_ABORT_SECONDS", 0.1)
    socket = FakeSocket()
    socket.scope[ws_route.TRANSPORT_SCOPE_KEY] = transport
    await ws_route.websocket_endpoint(socket)
    assert not aborted.is_set()
    await asyncio.wait_for(aborted.wait(), timeout=5)


async def test_rejected_connection_is_freed_at_once(monkeypatch):
    """The pending abort must not keep the server's connection object alive."""
    monkeypatch.setattr(ws_route, "AUTH_TIMEOUT_SECONDS", 0.5)
    async with _serving(monkeypatch) as (server, port):
        async with websockets.connect(f"ws://127.0.0.1:{port}/api/v1/ws") as client:
            await _until(lambda: server.server_state.connections)
            protocol = weakref.ref(next(iter(server.server_state.connections)))
            with pytest.raises(websockets.ConnectionClosed):
                await client.recv()
        await _until(lambda: gc.collect() >= 0 and protocol() is None)


async def test_ping_does_not_cut_off_a_slow_download(monkeypatch):
    size = 8_000_000
    manager = app.state.container.connection_manager
    async with _serving(monkeypatch) as (_server, port):
        async with _deaf_client(port) as send:
            await send(_frame(0x1, b'{"type": "auth", "token": "good"}'))
            await _until(lambda: manager.active_sessions() == 1)
            await manager.push("user", {"body": "x" * size})
            await send(_frame(0x1, b'{"type": "ping"}'))
            # Longer than the send timeout: the client has not caught up yet.
            await asyncio.sleep(1.0)
            received = 0
            async with asyncio.timeout(30):
                while received < size:
                    chunk = await send.receive(65536)
                    assert chunk, f"connection closed after {received} bytes"
                    received += len(chunk)
            assert manager.active_sessions() == 1


async def test_healthy_clients_are_served_and_leave_no_tasks(monkeypatch):
    monkeypatch.setattr(ws_route, "AUTH_TIMEOUT_SECONDS", 0.5)
    manager = app.state.container.connection_manager
    async with _serving(monkeypatch, keepalive=0.5) as (server, port):
        tasks_before = asyncio.all_tasks()
        url = f"ws://127.0.0.1:{port}/api/v1/ws"
        async with websockets.connect(url) as client:
            await client.send(json.dumps({"type": "auth", "token": "good"}))
            assert json.loads(await client.recv())["event"] == "connected"
            # Longer than the send timeout and the keepalive, with nothing to send.
            await asyncio.sleep(1.5)
            for n in range(1500):
                await manager.push("user", {"n": n})
            assert [json.loads(await client.recv())["data"]["n"] for _ in range(1500)] == list(
                range(1500)
            )
            await client.send(json.dumps({"type": "ping"}))
            assert json.loads(await client.recv()) == {"event": "pong"}
        for first_frame in (json.dumps({"type": "auth", "token": "bad"}), None):
            async with websockets.connect(url) as client:
                if first_frame:
                    await client.send(first_frame)
                with pytest.raises(websockets.ConnectionClosed) as closed:
                    await client.recv()
                assert closed.value.rcvd.code == ws_route.CLOSE_POLICY_VIOLATION
        await _released(server, tasks_before)


def test_transport_middleware_is_outermost():
    assert app.user_middleware[0].cls is ws_route.WebSocketTransportMiddleware
