"""A workspace named in the path is served only when X-Workspace-ID names the same one."""

import pytest
from sqlalchemy import select

from src.core.permissions import MEMBER_READ, WORKSPACE_DELETE, WORKSPACE_READ, WORKSPACE_UPDATE
from src.db.session import SessionFactory
from src.models.workspace import User, Workspace, WorkspaceMember
from tests.conftest import auth_headers, create_workspace, register_user, ws_headers

CALLS = [("get", {}), ("patch", {"json": {"name": "Taken over"}}), ("delete", {})]


async def _two_workspaces(client):
    """An attacker owning Alpha and a victim owning Beta."""
    attacker = await register_user(client, "attacker@example.com")
    victim = await register_user(client, "victim@example.com")
    alpha = await create_workspace(client, attacker, "Alpha")
    beta = await create_workspace(client, victim, "Beta")
    return attacker, victim, alpha, beta


async def _join(client, owner, ws, email: str, permissions: list[str]) -> str:
    """Add the account to `ws` under a new role and return the membership id."""
    role = await client.post(
        "/api/v1/roles",
        json={"name": "limited", "permissions": permissions},
        headers=ws_headers(owner, ws["id"]),
    )
    assert role.status_code == 201, role.text
    async with SessionFactory() as session:
        user_id = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        member = WorkspaceMember(
            workspace_id=ws["id"], user_id=user_id, role_id=role.json()["id"], status="active"
        )
        session.add(member)
        await session.commit()
        return member.id


async def _assert_refused(client, headers, target_id: str, method: str, kwargs: dict) -> None:
    resp = await client.request(
        method.upper(), f"/api/v1/workspaces/{target_id}", headers=headers, **kwargs
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "workspace_header_mismatch"
    async with SessionFactory() as session:
        assert (await session.get(Workspace, target_id)).name == "Beta"


@pytest.mark.parametrize(("method", "kwargs"), CALLS)
async def test_session_cannot_reach_another_workspace(app_client, method, kwargs):
    attacker, _, alpha, beta = await _two_workspaces(app_client)
    await _assert_refused(app_client, ws_headers(attacker, alpha["id"]), beta["id"], method, kwargs)


@pytest.mark.parametrize(("method", "kwargs"), CALLS)
async def test_api_key_cannot_reach_another_workspace(app_client, method, kwargs):
    attacker, _, alpha, beta = await _two_workspaces(app_client)
    key = await app_client.post(
        "/api/v1/api-keys",
        json={
            "name": "k",
            "permissions": [WORKSPACE_READ, WORKSPACE_UPDATE, WORKSPACE_DELETE],
        },
        headers=ws_headers(attacker, alpha["id"]),
    )
    assert key.status_code == 201, key.text
    headers = {"Authorization": f"Bearer {key.json()['key']}", "X-Workspace-ID": alpha["id"]}
    await _assert_refused(app_client, headers, beta["id"], method, kwargs)


@pytest.mark.parametrize(("method", "kwargs"), CALLS)
async def test_removed_member_cannot_reach_the_workspace(app_client, method, kwargs):
    attacker, victim, alpha, beta = await _two_workspaces(app_client)
    membership_id = await _join(app_client, victim, beta, "attacker@example.com", [WORKSPACE_READ])
    removed = await app_client.delete(
        f"/api/v1/members/{membership_id}", headers=ws_headers(victim, beta["id"])
    )
    assert removed.status_code == 204, removed.text
    await _assert_refused(app_client, ws_headers(attacker, alpha["id"]), beta["id"], method, kwargs)


@pytest.mark.parametrize(("method", "kwargs"), CALLS)
async def test_member_of_both_is_held_to_the_path_workspace(app_client, method, kwargs):
    attacker, victim, alpha, beta = await _two_workspaces(app_client)
    await _join(app_client, victim, beta, "attacker@example.com", [MEMBER_READ])
    await _assert_refused(app_client, ws_headers(attacker, alpha["id"]), beta["id"], method, kwargs)
    own_header = await app_client.request(
        method.upper(),
        f"/api/v1/workspaces/{beta['id']}",
        headers=ws_headers(attacker, beta["id"]),
        **kwargs,
    )
    assert own_header.status_code == 403, own_header.text
    assert own_header.json()["code"] == "permission_missing"


async def test_path_and_header_may_differ_in_letter_case(app_client):
    tokens = await register_user(app_client, "case@example.com")
    ws = await create_workspace(app_client, tokens)
    resp = await app_client.get(
        f"/api/v1/workspaces/{ws['id'].upper()}", headers=ws_headers(tokens, ws["id"])
    )
    assert resp.status_code == 200, resp.text


async def test_leaving_names_the_workspace_in_the_path_alone(app_client):
    attacker, victim, alpha, beta = await _two_workspaces(app_client)
    await _join(app_client, victim, beta, "attacker@example.com", [MEMBER_READ])
    resp = await app_client.delete(
        f"/api/v1/workspaces/{beta['id']}/membership",
        headers=ws_headers(attacker, alpha["id"]),
    )
    assert resp.status_code == 204, resp.text
    me = await app_client.get("/api/v1/auth/me", headers=auth_headers(attacker))
    assert [w["id"] for w in me.json()["workspaces"]] == [alpha["id"]]
