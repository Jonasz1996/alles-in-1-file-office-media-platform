"""Alle openbare links voor de beheerder (BACKLOG punt 22, app/routers/admin_links.py)."""

from __future__ import annotations

import pytest

from tests.factories import code_of
from tests.test_files import mkdir, new_user

pytestmark = pytest.mark.anyio
LINKS = "/api/v1/admin/links"


async def test_overzicht_en_intrekken(client, admin):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    me = (await client.get("/api/v1/auth/me", headers=eva)).json()
    vakantie = await mkdir(client, eva, me["root_id"], "Vakantie")
    weg = await mkdir(client, eva, me["root_id"], "Weg")
    r = await client.post(
        f"/api/v1/files/{vakantie}/links",
        json={"permission": "read", "label": "voor oma", "password": "geheim-123"},
        headers=eva,
    )
    assert r.status_code == 201, r.text
    link = r.json()["id"]
    r = await client.post(f"/api/v1/files/{weg}/links", json={"permission": "upload"}, headers=eva)
    assert r.status_code == 201, r.text
    # Een gewone deling en een link op iets in de prullenbak tellen niet mee
    assert (await client.delete(f"/api/v1/files/{weg}", headers=eva)).status_code in (200, 204)

    r = await client.get(LINKS, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["more"] is False
    [item] = body["links"]
    assert item["id"] == link and item["node_name"] == "Vakantie" and item["node_kind"] == "dir"
    assert item["owner_name"] == "eva" and item["owner_email"] == "eva@example.nl"
    assert item["permission"] == "read" and item["label"] == "voor oma"
    assert item["has_password"] is True and item["expired"] is False
    # Het adres zelf krijgt de beheerder niet
    assert "/s/" not in r.text and "token" not in r.text and "geheim" not in r.text

    # Alleen de beheerder
    assert (await client.get(LINKS, headers=eva)).status_code == 403
    assert (await client.delete(f"{LINKS}/{link}", headers=eva)).status_code == 403
    assert (await client.get(LINKS)).status_code == 401

    assert (await client.delete(f"{LINKS}/{link}", headers=headers)).status_code == 204
    assert (await client.get(LINKS, headers=headers)).json()["links"] == []
    shares = (await client.get(f"/api/v1/files/{vakantie}/shares", headers=eva)).json()
    assert all(s["type"] != "link" for s in shares)
    r = await client.delete(f"{LINKS}/{link}", headers=headers)
    assert r.status_code == 404 and code_of(r) == "share_not_found"

    # In het beveiligingslog: van Eva, door de beheerder
    events = (await client.get("/api/v1/admin/security/events", headers=headers)).json()["events"]
    removed = events[0]
    assert removed["kind"] == "link_removed" and removed["user_name"] == "eva"
    assert removed["actor_name"] == "Jonas" and removed["detail"] == vakantie


async def test_een_deling_met_een_gebruiker_is_geen_link(client, admin):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    await new_user(client, headers, "bram@example.nl")
    me = (await client.get("/api/v1/auth/me", headers=eva)).json()
    folder = await mkdir(client, eva, me["root_id"], "Samen")
    bram = (await client.get("/api/v1/users", headers=headers)).json()
    bram_id = next(u["id"] for u in (bram["users"] if isinstance(bram, dict) else bram)
                   if u["email"] == "bram@example.nl")  # fmt: skip
    r = await client.post(
        f"/api/v1/files/{folder}/shares", json={"user_id": bram_id, "permission": "read"},
        headers=eva,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    assert (await client.get(LINKS, headers=headers)).json()["links"] == []
    r = await client.delete(f"{LINKS}/{r.json()['id']}", headers=headers)
    assert r.status_code == 404
