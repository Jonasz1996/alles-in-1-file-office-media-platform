"""Meldingen (BACKLOG punt 7; app/notify.py en routers/notifications.py)."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import ArrRequest, User
from app.routers import notifications as notifications_router
from app.security import login_limiter
from tests.conftest import ADMIN
from tests.factories import PASSWORD, create_folder, create_user, maker

pytestmark = pytest.mark.anyio
URL = "/api/v1/notifications"
FIREFOX = "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0"
SAFARI = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.0 Safari/605.1.15"
)


async def login(client, email: str, agent: str = FIREFOX) -> dict[str, str]:
    login_limiter.reset()
    r = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"User-Agent": agent},
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_deling_lezen_en_weghalen(client, admin, settings):
    headers, _ = admin
    async with maker(settings)() as session:
        owner = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        eva = await create_user(session, "eva@voorbeeld.nl")
        folder = await create_folder(session, owner, name="Vakantie")
        await session.commit()
        eva_id, folder_id = eva.id, folder.id
    r = await client.post(
        f"/api/v1/files/{folder_id}/shares",
        json={"user_id": str(eva_id), "permission": "read"},
        headers=headers,
    )
    assert r.status_code == 201, r.text

    eva_h = await login(client, "eva@voorbeeld.nl")
    body = (await client.get(URL, headers=eva_h)).json()
    assert body["unread"] == 1
    [n] = body["items"]
    assert n["kind"] == "share" and n["params"]["name"] == "Vakantie" and not n["read"]
    assert n["link"] == "/gedeeld"
    # De eigenaar zelf krijgt niets
    assert (await client.get(URL, headers=headers)).json()["unread"] == 0

    assert (await client.post(f"{URL}/read", json={}, headers=eva_h)).status_code == 422
    r = await client.post(f"{URL}/read", json={"ids": [n["id"]]}, headers=eva_h)
    assert r.status_code == 204
    assert (await client.get(URL, headers=eva_h)).json()["unread"] == 0
    # Van een ander weghalen kan niet
    assert (await client.delete(f"{URL}/{n['id']}", headers=headers)).status_code == 404
    assert (await client.delete(f"{URL}/{n['id']}", headers=eva_h)).status_code == 204
    assert (await client.get(URL, headers=eva_h)).json()["items"] == []


async def test_nieuw_apparaat(client, admin, settings):
    email = ADMIN["email"]
    # De eerste login van het account: niets
    h = await login(client, email)
    assert (await client.get(URL, headers=h)).json()["items"] == []
    # Hetzelfde apparaat opnieuw: niets; een ander: wel
    await login(client, email)
    h = await login(client, email, SAFARI)
    [n] = (await client.get(URL, headers=h)).json()["items"]
    assert n["kind"] == "new_device" and "Safari" in n["params"]["device"]
    # Tweetaligheid 14/12: browser en os apart, zodat elke taal haar eigen zin maakt
    from app.notify_text import text

    assert n["params"]["browser"] == "Safari" and n["params"]["os"]
    assert f"from Safari on {n['params']['os']}." in text("new_device", n["params"], "en")[1]
    old = {"device": "Onbekend apparaat"}
    assert "from an unknown device." in text("new_device", old, "en")[1]
    assert "vanaf een onbekend apparaat." in text("new_device", old, "nl")[1]
    await login(client, email, SAFARI)
    assert len((await client.get(URL, headers=h)).json()["items"]) == 1


async def test_opslag_bijna_vol(client, admin, settings, monkeypatch):
    headers, _ = admin
    async with maker(settings)() as session:
        me = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        me.quota_bytes = 1000
        await session.commit()

    async def used(_session, _user_id):
        return 950

    monkeypatch.setattr(notifications_router, "used_bytes", used)
    [n] = (await client.get(URL, headers=headers)).json()["items"]
    assert n["kind"] == "quota" and n["params"]["percent"] == 95
    # Eén keer per dag
    assert len((await client.get(URL, headers=headers)).json()["items"]) == 1


async def test_verzoek_afgewezen(client, admin, settings):
    headers, _ = admin
    async with maker(settings)() as session:
        eva = await create_user(session, "eva@voorbeeld.nl")
        row = ArrRequest(user_id=eva.id, kind="movie", tmdb_id=27205, title="Inception")
        session.add(row)
        await session.commit()
        row_id = row.id
    r = await client.post(
        f"/api/v1/arr/requests/{row_id}/decline", json={"reason": "Al gezien"}, headers=headers
    )
    assert r.status_code == 200, r.text
    eva_h = await login(client, "eva@voorbeeld.nl")
    [n] = (await client.get(URL, headers=eva_h)).json()["items"]
    assert n["kind"] == "request" and n["params"]["state"] == "declined"
    assert n["params"]["title"] == "Inception" and n["params"]["reason"] == "Al gezien"


async def test_datadisk_bijna_vol_voor_beheerders(client, admin, settings, monkeypatch):
    """BACKLOG punt 16: meer dan cluster.DISK_FULL % vol geeft een beheerder één melding per
    dag; een gewone gebruiker krijgt hem niet."""
    headers, _ = admin
    monkeypatch.setattr(notifications_router, "disk_usage", lambda path: (85, 100))
    async with maker(settings)() as session:
        await create_user(session, "eva@voorbeeld.nl")
        await session.commit()
    eva = await login(client, "eva@voorbeeld.nl")
    assert (await client.get(URL, headers=eva)).json()["items"] == []

    [note] = (await client.get(URL, headers=headers)).json()["items"]
    assert note["kind"] == "disk" and note["link"] == "/beheer/opslag"
    assert note["params"] == {"node": settings.node_name, "percent": 85}
    # Vandaag niet nog eens
    assert len((await client.get(URL, headers=headers)).json()["items"]) == 1


async def test_datadisk_met_ruimte_geen_melding(client, admin, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(notifications_router, "disk_usage", lambda path: (80, 100))
    assert (await client.get(URL, headers=headers)).json()["items"] == []


@pytest.mark.anyio
async def test_backup_melding_voor_de_beheerders(client, admin, settings):
    """Meldingencentrum (UX 1-12): een reservekopie (db-backup, of backup-melding vanuit het
    cluster) geeft elke beheerder een melding; mislukt met een link naar Beheer → Opslag."""
    from app import cli

    headers, _ = admin
    await cli.tell_backup(settings, "failed", reason="pg_dump: geen ruimte")
    await cli.tell_backup(settings, "done", "platform-0043.db")
    items = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    backups = [(n["params"]["state"], n["link"]) for n in items if n["kind"] == "backup"]
    # Testronde 13/12: een geslaagde reservekopie is stil (niet in het belletje)
    assert backups == [("failed", "/beheer/opslag")]


def test_backup_tekst_zonder_ruwe_bestandsnaam():
    """Testronde 8-12: het cluster geeft het bestand van de dump mee als --waar; de melding
    toont dan "van de database" en geen platform-…-3f3e4323653b.dump."""
    from app import notify_text

    def done(where: str, lang: str = "nl") -> str:
        return notify_text.text("backup", {"state": "done", "where": where}, lang)[1]

    db = "Reservekopie van de database gelukt"
    assert done("platform-20261207-235326-3f3e4323653b.dump") == db
    assert done("/var/backups/platform/platform-0043.db") == db
    assert done("platform.sql.gz", "en") == "Database backup succeeded"
    assert done("TrueNAS") == "Reservekopie gelukt (TrueNAS)"
    assert done("") == "Reservekopie gelukt"
    assert notify_text.text("backup", {"state": "failed"})[1] == "Reservekopie mislukt"


@pytest.mark.anyio
async def test_oude_geslaagde_backups_weg_na_de_update(client, admin, settings, monkeypatch):
    """Online-test 13/12: van vóór de update stonden er nog "Reservekopie … gelukt ×27": de eerste
    keer dat de lijst gevraagd wordt, gaan ze weg (een mislukte blijft)."""
    from app import notify

    headers, _ = admin
    async with maker(settings)() as s:
        ids = list(await s.scalars(select(User.id).where(User.role == "admin")))
        for _ in range(3):
            await notify.add(s, ids, "backup", {"state": "done", "where": "x.db"})
        await notify.add(s, ids, "backup", {"state": "failed", "where": ""})
    monkeypatch.setattr(notifications_router, "_backups_forgotten", False)
    items = (await client.get(URL, headers=headers)).json()["items"]
    assert [n["params"]["state"] for n in items if n["kind"] == "backup"] == ["failed"]
