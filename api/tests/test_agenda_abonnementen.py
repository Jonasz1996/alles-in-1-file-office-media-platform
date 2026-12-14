"""Agenda-abonnementen (BACKLOG punt 34): app/subscriptions.py en /api/v1/agenda/subscriptions."""

from __future__ import annotations

import pytest

from app import subscriptions
from tests.factories import code_of
from tests.test_files import new_user
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

ME = "jonas@example.nl"
URL = "webcal://feestdagen.example.org/be.ics"


def feed(*events: tuple[str, str, str], name: str = "Feestdagen België") -> str:
    body = "".join(
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART;VALUE=DATE:{day}\r\nSUMMARY:{title}\r\nEND:VEVENT\r\n"
        for uid, day, title in events
    )
    return (
        f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\nX-WR-CALNAME:{name}\r\n"
        f"{body}END:VCALENDAR\r\n"
    )


@pytest.fixture
def bron(monkeypatch):
    """Een nagemaakt adres: de tekst staat in bron["tekst"]; elke ophaling telt."""
    state = {"tekst": feed(("kerst", "20261225", "Kerstmis"), ("nj", "20270101", "Nieuwjaar"))}
    state["urls"] = []

    state["vroeg"] = []  # (etag, modified) per ophaling
    state["etag"] = None  # een ETag die de bron meegeeft; dan 304 bij dezelfde

    async def fetch_page(url, *, allow_lan=False, etag=None, modified=None):
        import hashlib

        state["urls"].append((url, allow_lan))
        state["vroeg"].append((etag, modified))
        if isinstance(state["tekst"], Exception):
            raise state["tekst"]
        if etag is not None and etag == state["etag"]:
            return None
        raw = state["tekst"].encode()
        sha = hashlib.sha256(raw).hexdigest()
        return subscriptions.Page(state["tekst"], state["etag"], None, sha)

    monkeypatch.setattr(subscriptions, "fetch_page", fetch_page)
    return state


async def test_abonneren_verversen_en_alleen_lezen(client, admin, settings, bron):
    headers, _ = admin
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": URL}, headers=headers)
    assert r.status_code == 201, r.text
    sub = r.json()
    assert sub["name"] == "Feestdagen België" and sub["items"] == 2
    assert sub["source_url"] == "https://feestdagen.example.org/be.ics"
    assert sub["refreshed_at"] and sub["refresh_error"] is None
    # De beheerder mag een adres in het eigen netwerk
    assert bron["urls"][-1] == ("https://feestdagen.example.org/be.ics", True)

    overview = (await client.get("/api/v1/agenda", headers=headers)).json()
    assert [c["name"] for c in overview["calendars"]] == ["Persoonlijk", "Feestdagen België"]
    events = (
        await client.get(
            "/api/v1/agenda/events",
            params={"start": "2026-12-01T00:00:00Z", "end": "2027-01-31T00:00:00Z"},
            headers=headers,
        )
    ).json()
    assert sorted(e["summary"] for e in events) == ["Kerstmis", "Nieuwjaar"]
    kerst = next(e for e in events if e["summary"] == "Kerstmis")
    detail = (await client.get(f"/api/v1/agenda/events/{kerst['id']}", headers=headers)).json()
    assert detail["editable"] is False

    # Alleen lezen: geen afspraak erbij, niet importeren, niet via CalDAV
    r = await client.post(
        "/api/v1/agenda/events",
        json={
            "calendar_id": sub["id"],
            "summary": "x",
            "start": "2026-12-02T10:00:00Z",
            "end": "2026-12-02T11:00:00Z",
        },
        headers=headers,
    )
    assert r.status_code == 422 and code_of(r) == "agenda_read_only"
    r = await client.post(
        f"/api/v1/agenda/collections/{sub['id']}/import", json={"data": feed()}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "agenda_read_only"
    dav = await app_password(client, headers)
    slug_href = f"/remote.php/dav/calendars/{ME}/"
    r = await client.request("PROPFIND", slug_href, headers={**dav, "Depth": "1"})
    assert "abonnement-" in r.text
    slug = r.text.split("abonnement-", 1)[1].split("/", 1)[0]
    home = f"{slug_href}abonnement-{slug}/"
    r = await client.put(home + "x.ics", content=feed(("x", "20261202", "x")), headers=dav)
    assert r.status_code == 403
    r = await client.request("PROPFIND", home, headers={**dav, "Depth": "0"})
    assert "<d:write/>" not in r.text and "<d:read/>" in r.text

    # Verversen: Nieuwjaar weg, Pasen erbij, Kerstmis ongewijzigd (geen nieuwe stand)
    bron["tekst"] = feed(("kerst", "20261225", "Kerstmis"), ("pasen", "20270328", "Pasen"))
    r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
    assert r.status_code == 200 and r.json()["items"] == 2
    events = (
        await client.get(
            "/api/v1/agenda/events",
            params={"start": "2026-12-01T00:00:00Z", "end": "2027-01-31T00:00:00Z"},
            headers=headers,
        )
    ).json()
    assert [e["summary"] for e in events] == ["Kerstmis"] and events[0]["id"] == kerst["id"]

    # Een fout: de oude inhoud blijft, de reden staat erbij
    bron["tekst"] = subscriptions.SubscribeError("Het adres gaf 404")
    r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
    assert r.status_code == 422 and code_of(r) == "agenda_subscribe_failed"
    c = next(
        c
        for c in (await client.get("/api/v1/agenda", headers=headers)).json()["calendars"]
        if c["id"] == sub["id"]
    )
    assert c["refresh_error"] == "Het adres gaf 404" and c["items"] == 2

    # Weghalen: alleen een abonnement
    persoonlijk = overview["calendars"][0]["id"]
    r = await client.delete(f"/api/v1/agenda/collections/{persoonlijk}", headers=headers)
    assert r.status_code == 422
    r = await client.delete(f"/api/v1/agenda/collections/{sub['id']}", headers=headers)
    assert r.status_code == 204
    overview = (await client.get("/api/v1/agenda", headers=headers)).json()
    assert [c["name"] for c in overview["calendars"]] == ["Persoonlijk"]


async def test_geen_agenda_of_een_fout(client, admin, bron):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    bron["tekst"] = "<html>geen agenda</html>"
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": URL}, headers=eva)
    assert r.status_code == 422 and code_of(r) == "agenda_subscribe_failed"
    # Een gewone gebruiker: geen adres in het eigen netwerk
    assert bron["urls"][-1][1] is False
    bron["tekst"] = subscriptions.SubscribeError("Het adres reageert niet")
    r = await client.post(
        "/api/v1/agenda/subscriptions", json={"url": URL, "name": "School"}, headers=eva
    )
    assert r.status_code == 422
    # Er bleef niets achter
    cals = (await client.get("/api/v1/agenda", headers=eva)).json()["calendars"]
    assert [c["name"] for c in cals] == ["Persoonlijk"]


async def test_verversen_in_de_achtergrond(client, admin, settings, bron):
    headers, _ = admin
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": URL}, headers=headers)
    assert r.status_code == 201
    # Net ververst: niet aan de beurt
    assert await subscriptions.refresh_due(settings) == 0
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.models import DavCollection
    from tests.factories import maker

    async with maker(settings)() as s:
        await s.execute(
            update(DavCollection).values(refreshed_at=datetime.now(UTC) - timedelta(hours=2))
        )
        await s.commit()
    n = len(bron["urls"])
    assert await subscriptions.refresh_due(settings) == 1
    assert len(bron["urls"]) == n + 1


@pytest.mark.parametrize(
    "url",
    ["ftp://x.org/a.ics", "https://user:pw@x.org/a.ics", "javascript:alert(1)", "https://"],
)
def test_adres_dat_niet_kan(url):
    with pytest.raises(subscriptions.SubscribeError):
        subscriptions.clean_url(url)


async def test_eigen_netwerk_niet_voor_een_gewone_gebruiker():
    for host in ("127.0.0.1", "169.254.169.254", "[::1]"):
        with pytest.raises(subscriptions.SubscribeError):
            await subscriptions._check_host(f"http://{host}/a.ics", allow_lan=True)
    with pytest.raises(subscriptions.SubscribeError, match="beheerder"):
        await subscriptions._check_host("http://192.168.10.5/a.ics", allow_lan=False)
    await subscriptions._check_host("http://192.168.10.5/a.ics", allow_lan=True)


async def test_limieten_en_de_beheerder(client, admin, bron, monkeypatch):
    """BACKLOG punt 40: hooguit PER_USER abonnementen, en de beheerder ziet ze, fouten eerst."""
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    monkeypatch.setattr(subscriptions, "PER_USER", 2)
    # Elk een eigen adres: hetzelfde adres twee keer kan niet meer (webcheck 14/12)
    for name in ("School", "Sport"):
        r = await client.post(
            "/api/v1/agenda/subscriptions",
            json={"url": f"{URL}?{name.lower()}", "name": name},
            headers=eva,
        )
        assert r.status_code == 201, r.text
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": f"{URL}?derde"}, headers=eva)
    assert r.status_code == 422 and code_of(r) == "too_many"
    assert r.json()["detail"]["params"]["max"] == 2

    # Sport faalt bij het verversen
    sport = next(
        c
        for c in (await client.get("/api/v1/agenda", headers=eva)).json()["calendars"]
        if c["name"] == "Sport"
    )
    bron["tekst"] = subscriptions.SubscribeError("Het adres gaf 404")
    r = await client.post(f"/api/v1/agenda/collections/{sport['id']}/refresh", headers=eva)
    assert r.status_code == 422

    url = "/api/v1/admin/agenda/subscriptions"
    assert (await client.get(url, headers=eva)).status_code == 403
    page = (await client.get(url, headers=headers)).json()
    assert page["failing"] == 1
    assert [(s["name"], s["refresh_error"]) for s in page["subscriptions"]] == [
        ("Sport", "Het adres gaf 404"),
        ("School", None),
    ]
    assert page["subscriptions"][1]["items"] == 2
    assert page["subscriptions"][0]["owner_email"] == "eva@example.nl"
    # Weghalen door de beheerder; een gewone agenda kan zo niet weg
    assert (await client.delete(f"{url}/{sport['id']}", headers=headers)).status_code == 204
    persoonlijk = (await client.get("/api/v1/agenda", headers=eva)).json()["calendars"][0]
    assert (await client.delete(f"{url}/{persoonlijk['id']}", headers=headers)).status_code == 404
    names = [
        c["name"] for c in (await client.get("/api/v1/agenda", headers=eva)).json()["calendars"]
    ]
    assert names == ["Persoonlijk", "School"]


async def test_zuinig_verversen(client, admin, settings, bron):
    """BACKLOG punt 50: met een ETag vraagt de server de volgende keer met If-None-Match; een
    304 of dezelfde inhoud laat de items staan zoals ze waren."""
    import uuid

    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db import get_engine
    from app.models import DavCollection, DavObject

    headers, _ = admin
    bron["etag"] = '"v1"'
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": URL}, headers=headers)
    assert r.status_code == 201, r.text
    sub = r.json()
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)

    async def state() -> tuple[DavCollection, int]:
        async with maker() as session:
            c = await session.get(DavCollection, uuid.UUID(sub["id"]))
            seq = c.seq
            n = len((await session.scalars(select(DavObject).where(
                DavObject.collection_id == c.id, DavObject.deleted.is_(False)))).all())  # fmt: skip
            assert n == 2
            return c, seq

    c, seq = await state()
    assert c.source_etag == '"v1"' and c.source_hash
    # Ververs: de bron zegt 304
    r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["items"] == 2 and r.json()["refresh_error"] is None
    assert bron["vroeg"][-1] == ('"v1"', None)
    assert (await state())[1] == seq
    # Zonder ETag, zelfde inhoud: ook niets te doen
    bron["etag"] = None
    r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
    assert r.status_code == 200 and r.json()["items"] == 2
    assert (await state())[1] == seq
    # Nieuwe inhoud: wel vergeleken
    bron["tekst"] = feed(("kerst", "20261225", "Kerstmis"), ("pasen", "20270328", "Pasen"))
    r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
    assert r.json()["items"] == 2
    assert (await state())[1] > seq


async def test_naam_kleur_en_verversinterval(client, admin, settings, bron):
    """Per abonnement een naam, kleur en verversinterval (0046), ook achteraf te wijzigen."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.models import DavCollection
    from tests.factories import maker

    headers, _ = admin
    r = await client.post(
        "/api/v1/agenda/subscriptions",
        json={"url": URL, "name": "Feest", "color": "#ff8800", "refresh_minutes": 360},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    sub = r.json()
    assert (sub["name"], sub["color"], sub["refresh_minutes"]) == ("Feest", "#ff8800", 360)
    # Te vaak of geen kleur: 422
    for bad in ({"refresh_minutes": 5}, {"color": "rood"}, {"refresh_minutes": 99999}):
        r = await client.patch(f"/api/v1/agenda/collections/{sub['id']}", json=bad, headers=headers)
        assert r.status_code == 422, bad

    # Twee uur geleden ververst: met 6 uur nog niet aan de beurt, met 1 uur wel
    async def zet(uur: int) -> None:
        async with maker(settings)() as s:
            await s.execute(
                update(DavCollection).values(refreshed_at=datetime.now(UTC) - timedelta(hours=uur))
            )
            await s.commit()

    await zet(2)
    assert await subscriptions.refresh_due(settings) == 0
    r = await client.patch(
        f"/api/v1/agenda/collections/{sub['id']}",
        json={"name": "Feestdagen", "color": "#0055aa", "refresh_minutes": 60},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert (r.json()["name"], r.json()["color"], r.json()["refresh_minutes"]) == (
        "Feestdagen",
        "#0055aa",
        60,
    )
    await zet(2)
    assert await subscriptions.refresh_due(settings) == 1

    cals = (await client.get("/api/v1/agenda", headers=headers)).json()["calendars"]
    eigen = next(c for c in cals if not c["source_url"])
    assert eigen["refresh_minutes"] is None
    # Een eigen agenda: naam en kleur wel, interval niet
    r = await client.patch(
        f"/api/v1/agenda/collections/{eigen['id']}", json={"refresh_minutes": 60}, headers=headers
    )
    assert r.status_code == 422 and code_of(r) == "agenda_not_subscription"
    r = await client.patch(
        f"/api/v1/agenda/collections/{eigen['id']}", json={"color": "#123456"}, headers=headers
    )
    assert r.status_code == 200 and r.json()["color"] == "#123456"


async def test_hetzelfde_adres_niet_twee_keer(client, admin, bron):
    """Webcheck 14/12: de afvalkalender stond dubbel in de agenda."""
    headers, _ = admin
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": URL}, headers=headers)
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/agenda/subscriptions", json={"url": URL}, headers=headers)
    assert r.status_code == 409 and code_of(r) == "agenda_subscription_exists"
