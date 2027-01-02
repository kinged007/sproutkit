"""Setting a member's password signs in as them, so it needs all they hold."""

from __future__ import annotations

from tests.conftest import auth_headers, create_workspace, login, ws_headers
from tests.test_api_key_grant_cap import NEW_PASSWORD, Workspace, ws  # noqa: F401


async def _set_password(ws: Workspace, target: dict, headers: dict):  # noqa: F811
    return await ws.client.post(
        f"/api/v1/users/{target['id']}/password",
        json={"new_password": NEW_PASSWORD},
        headers=headers,
    )


async def _can_sign_in(ws: Workspace, email: str) -> bool:  # noqa: F811
    resp = await ws.client.post(
        "/api/v1/auth/login", json={"email": email, "password": NEW_PASSWORD}
    )
    return resp.status_code == 200


async def test_password_of_a_member_holding_more_is_refused(ws):  # noqa: F811
    await ws.new_role("helpdesk", ["profile:update"])
    admin = await ws.member("admin@example.com", "admin")
    helper = await ws.member("help@example.com", "helpdesk")

    resp = await _set_password(ws, admin, helper["headers"])

    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "permission_not_held"
    assert not await _can_sign_in(ws, "admin@example.com")


async def test_password_of_a_member_holding_no_more_is_allowed(ws):  # noqa: F811
    await ws.new_role("helpdesk", ["profile:update"])
    await ws.new_role("bare", [])
    helper = await ws.member("help@example.com", "helpdesk")
    bare = await ws.member("bare@example.com", "bare")
    admin = await ws.member("admin@example.com", "admin")
    peer = await ws.member("peer@example.com", "admin")

    assert (await _set_password(ws, bare, helper["headers"])).status_code == 204
    assert (await _set_password(ws, peer, admin["headers"])).status_code == 204
    assert (await _set_password(ws, admin, ws.headers)).status_code == 204
    assert await _can_sign_in(ws, "bare@example.com")


async def test_password_of_a_member_of_another_workspace_is_refused(ws):  # noqa: F811
    admin = await ws.member("admin@example.com", "admin")
    target = await ws.member("viewer@example.com", "viewer")
    tokens = await login(ws.client, "viewer@example.com")
    await create_workspace(ws.client, tokens, "Their Own")

    for headers in (admin["headers"], ws.headers):
        resp = await _set_password(ws, target, headers)
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == "password_shared_account"
    assert not await _can_sign_in(ws, "viewer@example.com")
    assert (await ws.client.get("/api/v1/auth/me", headers=auth_headers(tokens))).status_code == 200


async def test_deployment_admin_may_set_a_shared_account_password(ws):  # noqa: F811
    from src.db.session import SessionFactory
    from src.models.workspace import User

    target = await ws.member("viewer@example.com", "viewer")
    await create_workspace(ws.client, await login(ws.client, "viewer@example.com"), "Their Own")
    root = await ws.member("root@example.com", "viewer")
    async with SessionFactory() as session:
        (await session.get(User, root["id"])).is_superuser = True
        await session.commit()
    root_headers = ws_headers(await login(ws.client, "root@example.com"), ws.id)

    assert (await _set_password(ws, target, root_headers)).status_code == 204


async def test_delegated_profile_edit_cannot_change_the_email(ws):  # noqa: F811
    target = await ws.member("viewer@example.com", "viewer")

    resp = await ws.client.patch(
        f"/api/v1/users/{target['id']}/profile",
        json={"email": "other@example.com"},
        headers=ws.headers,
    )

    assert resp.status_code == 422, resp.text


async def test_password_of_an_account_invited_elsewhere_is_refused(ws):  # noqa: F811
    target = await ws.member("viewer@example.com", "viewer")
    other = await create_workspace(ws.client, await login(ws.client, "owner@example.com"), "Other")
    owner = ws_headers(await login(ws.client, "owner@example.com"), other["id"])
    roles = (await ws.client.get("/api/v1/roles", headers=owner)).json()
    invited = await ws.client.post(
        "/api/v1/invitations",
        json={
            "email": "viewer@example.com",
            "role_id": next(r["id"] for r in roles if r["name"] == "admin"),
        },
        headers=owner,
    )
    assert invited.status_code == 201, invited.text

    resp = await _set_password(ws, target, ws.headers)

    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "password_shared_account"
