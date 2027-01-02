"""A key never grants more than its own permissions, whatever its creator's role."""

from __future__ import annotations

import pytest

from src.core.permissions import permissions_for_role
from src.settings import settings
from tests.conftest import (
    auth_headers,
    create_workspace,
    invitation_token,
    register_user,
    ws_headers,
)

NEW_PASSWORD = "Sup3rSecret!-new"
BEYOND = permissions_for_role("admin")


class Workspace:
    def __init__(self, client, owner: dict, ws_id: str) -> None:
        self.client = client
        self.headers = ws_headers(owner, ws_id)
        self.id = ws_id

    async def role(self, name: str) -> dict:
        roles = (await self.client.get("/api/v1/roles", headers=self.headers)).json()
        return next(r for r in roles if r["name"] == name)

    async def new_role(self, name: str, permissions: list[str]) -> dict:
        resp = await self.client.post(
            "/api/v1/roles",
            json={"name": name, "permissions": permissions},
            headers=self.headers,
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    async def member(self, email: str, role_name: str) -> dict:
        user = await register_user(self.client, email)
        invite = await self.client.post(
            "/api/v1/invitations",
            json={"email": email, "role_id": (await self.role(role_name))["id"]},
            headers=self.headers,
        )
        accepted = await self.client.post(
            "/api/v1/invitations/accept",
            params={"token": await invitation_token(invite.json()["id"])},
            headers=auth_headers(user),
        )
        assert accepted.status_code == 200, accepted.text
        members = (await self.client.get("/api/v1/members", headers=self.headers)).json()
        row = next(m for m in members if m["email"] == email)
        return {**row, "headers": ws_headers(user, self.id)}

    async def key(self, *permissions: str, headers: dict | None = None) -> dict:
        resp = await self.client.post(
            "/api/v1/api-keys",
            json={"name": "k", "permissions": list(permissions)},
            headers=headers or self.headers,
        )
        assert resp.status_code == 201, resp.text
        return {"Authorization": f"Bearer {resp.json()['key']}", "X-Workspace-ID": self.id}


@pytest.fixture
async def ws(app_client) -> Workspace:
    owner = await register_user(app_client, "owner@example.com")
    return Workspace(app_client, owner, (await create_workspace(app_client, owner))["id"])


def _refused(resp) -> None:
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "permission_not_held"


async def test_key_cannot_create_a_role_above_its_permissions(ws):
    key = await ws.key("role:create")

    _refused(
        await ws.client.post(
            "/api/v1/roles", json={"name": "boss", "permissions": BEYOND}, headers=key
        )
    )

    within = await ws.client.post(
        "/api/v1/roles", json={"name": "ok", "permissions": ["role:create"]}, headers=key
    )
    assert within.status_code == 201, within.text


async def test_key_cannot_widen_a_role_above_its_permissions(ws):
    role = await ws.new_role("helper", [])
    key = await ws.key("role:create")

    _refused(
        await ws.client.patch(
            f"/api/v1/roles/{role['id']}", json={"permissions": BEYOND}, headers=key
        )
    )

    described = await ws.client.patch(
        f"/api/v1/roles/{role['id']}", json={"name": "helper", "description": "d"}, headers=key
    )
    assert described.status_code == 200, described.text


async def test_key_cannot_promote_a_member_above_its_permissions(ws):
    member = await ws.member("viewer@example.com", "viewer")
    within = await ws.new_role("updater", ["member:update"])
    key = await ws.key("member:update")
    url = f"/api/v1/members/{member['membership_id']}"

    admin = await ws.role("admin")
    _refused(await ws.client.patch(url, json={"role_id": admin["id"]}, headers=key))

    resp = await ws.client.patch(url, json={"role_id": within["id"]}, headers=key)
    assert resp.status_code == 200, resp.text


async def test_key_cannot_reactivate_a_member_above_its_permissions(ws):
    member = await ws.member("admin@example.com", "admin")
    url = f"/api/v1/members/{member['membership_id']}"
    assert (await ws.client.post(f"{url}/suspend", headers=ws.headers)).status_code == 200
    key = await ws.key("member:update")

    _refused(await ws.client.post(f"{url}/reactivate", headers=key))

    assert (await ws.client.post(f"{url}/reactivate", headers=ws.headers)).status_code == 200


async def test_key_cannot_mint_a_notification_scope_it_does_not_hold(ws):
    key = await ws.key("apikey:create")

    for scope in ("notification:read", "notification:update"):
        _refused(
            await ws.client.post(
                "/api/v1/api-keys", json={"name": "child", "permissions": [scope]}, headers=key
            )
        )

    holder = await ws.key("apikey:create", "notification:read")
    await ws.key("notification:read", headers=holder)


async def test_key_cannot_set_a_member_password(ws):
    member = await ws.member("admin@example.com", "admin")
    key = await ws.key("profile:update")
    url = f"/api/v1/users/{member['id']}/password"

    resp = await ws.client.post(url, json={"new_password": NEW_PASSWORD}, headers=key)

    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "api_key_not_allowed"
    login = await ws.client.post(
        "/api/v1/auth/login", json={"email": "admin@example.com", "password": NEW_PASSWORD}
    )
    assert login.status_code == 401
    by_session = await ws.client.post(url, json={"new_password": NEW_PASSWORD}, headers=ws.headers)
    assert by_session.status_code == 204, by_session.text


async def test_session_grants_are_not_capped(ws):
    admin = await ws.member("admin@example.com", "admin")
    member = await ws.member("viewer@example.com", "viewer")
    as_admin = admin["headers"]

    created = await ws.client.post(
        "/api/v1/roles", json={"name": "lead", "permissions": BEYOND}, headers=as_admin
    )
    assert created.status_code == 201, created.text
    widened = await ws.client.patch(
        f"/api/v1/roles/{created.json()['id']}",
        json={"permissions": BEYOND[:-1]},
        headers=as_admin,
    )
    assert widened.status_code == 200, widened.text
    promoted = await ws.client.patch(
        f"/api/v1/members/{member['membership_id']}",
        json={"role_id": created.json()["id"]},
        headers=as_admin,
    )
    assert promoted.status_code == 200, promoted.text
    await ws.key("notification:read", headers=as_admin)


async def test_key_cannot_create_a_manager_role_by_name(ws):
    """Holders of a role named `admin` pass the manager gates, whatever it lists."""
    admin = await ws.role("admin")
    await ws.client.patch(
        f"/api/v1/roles/{admin['id']}", json={"name": "staff"}, headers=ws.headers
    )
    key = await ws.key("role:create")

    _refused(
        await ws.client.post(
            "/api/v1/roles", json={"name": "Admin", "permissions": []}, headers=key
        )
    )


async def test_key_cannot_hand_out_a_trimmed_admin_role(ws):
    admin = await ws.role("admin")
    member = await ws.member("viewer@example.com", "viewer")
    resp = await ws.client.patch(
        f"/api/v1/roles/{admin['id']}", json={"permissions": ["member:create"]}, headers=ws.headers
    )
    assert resp.status_code == 200, resp.text
    key = await ws.key("member:update", "member:create")

    _refused(
        await ws.client.patch(
            f"/api/v1/members/{member['membership_id']}",
            json={"role_id": admin["id"]},
            headers=key,
        )
    )
    _refused(
        await ws.client.post(
            "/api/v1/invitations",
            json={"email": "second@example.com", "role_id": admin["id"]},
            headers=key,
        )
    )


async def test_key_may_narrow_a_role_holding_more_than_the_key(ws):
    role = await ws.new_role("helper", ["member:read", "audit:read"])
    key = await ws.key("role:create")

    resp = await ws.client.patch(
        f"/api/v1/roles/{role['id']}", json={"permissions": ["audit:read"]}, headers=key
    )

    assert resp.status_code == 200, resp.text


async def test_key_holding_the_permissions_may_grant_them(ws):
    member = await ws.member("viewer@example.com", "viewer")
    admin = await ws.role("admin")
    key = await ws.key(*admin["permissions"])

    resp = await ws.client.patch(
        f"/api/v1/members/{member['membership_id']}", json={"role_id": admin["id"]}, headers=key
    )

    assert resp.status_code == 200, resp.text


async def test_key_may_demote_a_member(ws):
    member = await ws.member("admin@example.com", "admin")
    bare = await ws.new_role("bare", [])
    key = await ws.key("member:update")

    resp = await ws.client.patch(
        f"/api/v1/members/{member['membership_id']}", json={"role_id": bare["id"]}, headers=key
    )

    assert resp.status_code == 200, resp.text


async def test_key_cannot_rename_roles_that_single_workspace_joins_by_name(ws, monkeypatch):
    monkeypatch.setattr(settings, "single_workspace", True)
    viewer = await ws.role("viewer")
    custom = await ws.new_role("custom", ["apikey:create", "member:delete"])
    key = await ws.key("role:create")

    for role, name in ((viewer, "old-viewer"), (custom, "viewer")):
        resp = await ws.client.patch(
            f"/api/v1/roles/{role['id']}", json={"name": name}, headers=key
        )
        assert resp.status_code == 403, resp.text
        assert resp.json()["code"] == "api_key_not_allowed"

    newcomer = await register_user(ws.client, "newcomer@example.com")
    me = await ws.client.get("/api/v1/auth/me", headers=auth_headers(newcomer))
    assert [w["role"] for w in me.json()["workspaces"]] == ["viewer"]
