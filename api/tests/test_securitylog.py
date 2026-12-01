"""Het beveiligingslog (BACKLOG punt 2, app/securitylog.py)."""

from __future__ import annotations

import pytest

from tests.conftest import ADMIN
from tests.test_files import mkdir

pytestmark = pytest.mark.anyio
EVENTS = "/api/v1/admin/security/events"


async def test_login_and_admin_actions_are_logged(client, admin):
    headers, _ = admin
    bad = {"email": ADMIN["email"], "password": "fout-fout-fout"}
    assert (await client.post("/api/v1/auth/login", json=bad)).status_code == 401
    nobody = {"email": "niemand@example.nl", "password": "fout-fout-fout"}
    assert (await client.post("/api/v1/auth/login", json=nobody)).status_code == 401
    good = {"email": ADMIN["email"], "password": ADMIN["password"]}
    assert (await client.post("/api/v1/auth/login", json=good)).status_code == 200
    eva = {
        "email": "eva@example.nl",
        "display_name": "Eva",
        "password": "lang-genoeg-456",
        "role": "user",
    }
    r = await client.post("/api/v1/users", json=eva, headers=headers)
    assert r.status_code == 201, r.text
    eva_id = r.json()["id"]
    r = await client.patch(f"/api/v1/users/{eva_id}", json={"disabled": True}, headers=headers)
    assert r.status_code == 200, r.text

    r = await client.get(EVENTS, headers=headers)
    assert r.status_code == 200, r.text
    page = r.json()
    kinds = [e["kind"] for e in page["events"]]
    # De nieuwste eerst
    assert kinds[:5] == ["user_blocked", "user_created", "login_ok", "login_failed", "login_failed"]
    blocked, created, ok, nobody_ev, wrong = page["events"][:5]
    assert blocked["user_name"] == "Eva" and blocked["actor_name"] == "Jonas"
    assert created["detail"] == "rol user"
    assert ok["user_name"] == "Jonas" and ok["ip"]
    assert nobody_ev["user_id"] is None and nobody_ev["email"] == "niemand@example.nl"
    assert wrong["user_name"] == "Jonas"
    # Geen wachtwoorden in het log
    assert "fout-fout-fout" not in r.text and "lang-genoeg" not in r.text

    r = await client.get(EVENTS, params={"kind": "login_failed"}, headers=headers)
    assert [e["kind"] for e in r.json()["events"]] == ["login_failed", "login_failed"]
    assert (await client.get(EVENTS, params={"kind": "onzin"}, headers=headers)).status_code == 422


async def test_only_admins(client, admin):
    headers, _ = admin
    eva = {
        "email": "eva@example.nl",
        "display_name": "Eva",
        "password": "lang-genoeg-456",
        "role": "user",
    }
    assert (await client.post("/api/v1/users", json=eva, headers=headers)).status_code == 201
    r = await client.post(
        "/api/v1/auth/login", json={"email": eva["email"], "password": eva["password"]}
    )
    eva_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(EVENTS, headers=eva_headers)).status_code == 403
    assert (await client.get(EVENTS)).status_code == 401


async def test_link_created_and_removed(client, admin):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    folder = await mkdir(client, headers, me["root_id"], "Vakantie")
    r = await client.post(
        f"/api/v1/files/{folder}/links", json={"permission": "read"}, headers=headers
    )
    assert r.status_code == 201, r.text
    link = r.json()["id"]
    assert (await client.delete(f"/api/v1/shares/{link}", headers=headers)).status_code == 204
    kinds = [e["kind"] for e in (await client.get(EVENTS, headers=headers)).json()["events"]]
    assert kinds[:2] == ["link_removed", "link_created"]
