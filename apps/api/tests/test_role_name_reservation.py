"""The `admin` name grants manager rights, so only the owner can give or take it."""

from __future__ import annotations

import pytest

from src.settings import settings
from tests.conftest import auth_headers, register_user
from tests.test_api_key_grant_cap import Workspace, ws  # noqa: F401


async def _designer(ws: Workspace) -> tuple[dict, dict, dict]:  # noqa: F811
    """A non-manager with `role:create`, and the seeded admin role renamed away."""
    own = await ws.new_role("designer", ["role:create", "role:read", "member:create"])
    admin = await ws.role("admin")
    renamed = await ws.client.patch(
        f"/api/v1/roles/{admin['id']}", json={"name": "staff"}, headers=ws.headers
    )
    assert renamed.status_code == 200, renamed.text
    return await ws.member("designer@example.com", "designer"), own, admin


def _reserved(resp) -> None:
    assert resp.status_code == 403, resp.text
    assert resp.json()["code"] == "role_name_reserved"


async def test_role_creator_cannot_take_the_admin_name(ws):  # noqa: F811
    designer, own, _ = await _designer(ws)

    for name in ("admin", " Admin ", "ADMIN\t"):
        _reserved(
            await ws.client.patch(
                f"/api/v1/roles/{own['id']}", json={"name": name}, headers=designer["headers"]
            )
        )
        _reserved(
            await ws.client.post(
                "/api/v1/roles",
                json={"name": name, "permissions": []},
                headers=designer["headers"],
            )
        )


async def test_only_the_owner_renames_the_admin_role(ws):  # noqa: F811
    admin = await ws.member("admin@example.com", "admin")
    seeded = await ws.role("admin")
    url = f"/api/v1/roles/{seeded['id']}"

    _reserved(await ws.client.patch(url, json={"name": "staff"}, headers=admin["headers"]))

    recased = await ws.client.patch(url, json={"name": "Admin"}, headers=admin["headers"])
    assert recased.status_code == 200, recased.text
    away = await ws.client.patch(url, json={"name": "staff"}, headers=ws.headers)
    assert away.status_code == 200, away.text
    back = await ws.client.patch(url, json={"name": "admin"}, headers=ws.headers)
    assert back.status_code == 200, back.text


async def test_non_manager_cannot_invite_into_a_trimmed_admin_role(ws):  # noqa: F811
    seeded = await ws.role("admin")
    trimmed = await ws.client.patch(
        f"/api/v1/roles/{seeded['id']}", json={"permissions": ["member:create"]}, headers=ws.headers
    )
    assert trimmed.status_code == 200, trimmed.text
    await ws.new_role("recruiter", ["member:create"])
    recruiter = await ws.member("recruiter@example.com", "recruiter")

    resp = await ws.client.post(
        "/api/v1/invitations",
        json={"email": "second@example.com", "role_id": seeded["id"]},
        headers=recruiter["headers"],
    )

    assert resp.status_code == 403, resp.text
    by_owner = await ws.client.post(
        "/api/v1/invitations",
        json={"email": "third@example.com", "role_id": seeded["id"]},
        headers=ws.headers,
    )
    assert by_owner.status_code == 201, by_owner.text


async def test_only_a_manager_renames_roles_that_newcomers_join_by_name(
    ws,  # noqa: F811
    monkeypatch,
):
    await ws.new_role("designer", ["role:create", "role:read"])
    wide = await ws.new_role("wide", ["apikey:create", "member:delete"])
    spare = await ws.new_role("spare", [])
    viewer = await ws.role("viewer")
    designer = await ws.member("designer@example.com", "designer")
    admin = await ws.member("admin@example.com", "admin")
    monkeypatch.setattr(settings, "single_workspace", True)

    async def rename(role, name, headers):
        return await ws.client.patch(
            f"/api/v1/roles/{role['id']}", json={"name": name}, headers=headers
        )

    _reserved(await rename(viewer, "old-viewer", designer["headers"]))
    ordinary = await rename(spare, "spare-2", designer["headers"])
    assert ordinary.status_code == 200, ordinary.text
    assert (await rename(viewer, "old-viewer", admin["headers"])).status_code == 200
    _reserved(await rename(wide, " Viewer ", designer["headers"]))
    assert (await rename(wide, "viewer", admin["headers"])).status_code == 200


async def test_renaming_the_default_roles_does_not_auto_join_newcomers_as_admin(
    ws,  # noqa: F811
    monkeypatch,
):
    await ws.new_role("designer", ["role:create", "role:read"])
    defaults = [await ws.role("viewer"), await ws.role("editor")]
    designer = await ws.member("designer@example.com", "designer")
    for role in defaults:
        resp = await ws.client.patch(
            f"/api/v1/roles/{role['id']}",
            json={"name": f"old-{role['name']}"},
            headers=designer["headers"],
        )
        assert resp.status_code == 200, resp.text
    monkeypatch.setattr(settings, "single_workspace", True)

    newcomer = await register_user(ws.client, "second@example.com")

    me = await ws.client.get("/api/v1/auth/me", headers=auth_headers(newcomer))
    [joined] = me.json()["workspaces"]
    assert joined["role"] not in ("owner", "admin")


@pytest.mark.parametrize(
    ("renames", "joins_as"),
    [
        ({"admin": "Manager", "viewer": "Reader", "editor": "Writer"}, ["Reader"]),
        ({"admin": "bosses", "viewer": "zz-reader", "editor": "zz-writer"}, ["zz-reader"]),
    ],
)
async def test_renamed_seeded_roles_do_not_auto_join_with_admin_permissions(
    ws,  # noqa: F811
    monkeypatch,
    renames,
    joins_as,
):
    for old, new in renames.items():
        role = await ws.role(old)
        resp = await ws.client.patch(
            f"/api/v1/roles/{role['id']}", json={"name": new}, headers=ws.headers
        )
        assert resp.status_code == 200, resp.text
    monkeypatch.setattr(settings, "single_workspace", True)

    newcomer = await register_user(ws.client, "second@example.com")

    me = await ws.client.get("/api/v1/auth/me", headers=auth_headers(newcomer))
    assert [w["role"] for w in me.json()["workspaces"]] == joins_as


async def test_newcomer_joins_nothing_when_only_wide_roles_remain(
    ws,  # noqa: F811
    monkeypatch,
):
    for name in ("viewer", "editor"):
        role = await ws.role(name)
        resp = await ws.client.patch(
            f"/api/v1/roles/{role['id']}",
            json={"name": f"wide-{name}", "permissions": ["member:update"]},
            headers=ws.headers,
        )
        assert resp.status_code == 200, resp.text
    admin = await ws.role("admin")
    await ws.client.patch(
        f"/api/v1/roles/{admin['id']}", json={"name": "bosses"}, headers=ws.headers
    )
    monkeypatch.setattr(settings, "single_workspace", True)

    newcomer = await register_user(ws.client, "second@example.com")

    me = await ws.client.get("/api/v1/auth/me", headers=auth_headers(newcomer))
    assert me.json()["workspaces"] == []
