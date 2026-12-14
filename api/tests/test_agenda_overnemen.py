"""Een andere agenda-app overnemen via haar iCal-adres (app/agenda_takeover.py,
POST /api/v1/agenda/takeover en `app.cli agenda-import`, docs/agenda-plugin.md)."""

from __future__ import annotations

import pytest

from app import agenda_takeover, cli, subscriptions
from tests.factories import create_user, maker
from tests.test_files import new_user

pytestmark = pytest.mark.anyio
API = "/api/v1/agenda"
OUD = "http://192.168.105.172:5269/ics"


def feed(*events: tuple[str, str, str], name: str | None = None) -> str:
    body = "".join(
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART:{start}\r\nDTEND:{start}\r\nSUMMARY:{title}\r\n"
        "END:VEVENT\r\n"
        for uid, start, title in events
    )
    head = f"X-WR-CALNAME:{name}\r\n" if name else ""
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//los//NL\r\n{head}{body}END:VCALENDAR\r\n"


@pytest.fixture
def bron(monkeypatch):
    state = {"tekst": feed(("a@los", "20261205T080000Z", "Training"),
                           ("b@los", "20261206T090000Z", "Zwemmen"))}  # fmt: skip
    state["vragen"] = []

    async def fetch(url, *, allow_lan=False):
        state["vragen"].append((url, allow_lan))
        if isinstance(state["tekst"], Exception):
            raise state["tekst"]
        return state["tekst"]

    monkeypatch.setattr(subscriptions, "fetch", fetch)
    return state


async def _summaries(client, headers, calendar_id: str) -> list[str]:
    r = await client.get(
        f"{API}/events",
        params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-31T00:00:00Z"},
        headers=headers,
    )
    return sorted(e["summary"] for e in r.json() if e["calendar_id"] == calendar_id)


async def test_overnemen_in_een_nieuwe_agenda_en_opnieuw(client, admin, bron):
    headers, _ = admin
    r = await client.post(f"{API}/takeover", json={"url": OUD}, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["calendar_name"] == "Agenda" and out["added"] == 2 and out["updated"] == 0
    assert bron["vragen"] == [(OUD, True)]  # beheerder: het eigen netwerk mag
    cal = out["calendar_id"]
    assert await _summaries(client, headers, cal) == ["Training", "Zwemmen"]
    # Gewone agenda: bewerkbaar, geen abonnement
    info = (await client.get(API, headers=headers)).json()["calendars"]
    mine = next(c for c in info if c["id"] == cal)
    assert mine["source_url"] is None

    # Opnieuw (vlak voor de losse app weggaat): dezelfde agenda, geen dubbels
    bron["tekst"] = feed(("a@los", "20261205T080000Z", "Training (verzet)"),
                         ("b@los", "20261206T090000Z", "Zwemmen"),
                         ("c@los", "20261207T090000Z", "Lopen"))  # fmt: skip
    out = (await client.post(f"{API}/takeover", json={"url": OUD}, headers=headers)).json()
    assert out["calendar_id"] == cal and out["added"] == 1 and out["updated"] == 2
    assert await _summaries(client, headers, cal) == ["Lopen", "Training (verzet)", "Zwemmen"]


async def test_naam_bestaande_agenda_en_fouten(client, admin, bron):
    headers, _ = admin
    bron["tekst"] = feed(("a@los", "20261205T080000Z", "Training"), name="Sport")
    out = (await client.post(f"{API}/takeover", json={"url": OUD}, headers=headers)).json()
    assert out["calendar_name"] == "Sport"
    out = (
        await client.post(f"{API}/takeover", json={"url": OUD, "name": "Gezin"}, headers=headers)
    ).json()
    assert out["calendar_name"] == "Gezin"

    # In een bestaande agenda
    [own] = [c for c in (await client.get(API, headers=headers)).json()["calendars"]
             if c["name"] == "Persoonlijk"]  # fmt: skip
    body = {"url": OUD, "calendar_id": own["id"]}
    out = (await client.post(f"{API}/takeover", json=body, headers=headers)).json()
    assert out["calendar_id"] == own["id"] and out["added"] == 1

    # Geen agenda op het adres, of een fout bij ophalen: 422 en niets gemaakt
    before = len((await client.get(API, headers=headers)).json()["calendars"])
    bron["tekst"] = "<html>niet hier</html>"
    r = await client.post(f"{API}/takeover", json={"url": OUD, "name": "X"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "agenda_takeover_failed"
    bron["tekst"] = subscriptions.SubscribeError("Het adres reageert niet")
    r = await client.post(f"{API}/takeover", json={"url": OUD, "name": "X"}, headers=headers)
    assert r.status_code == 422 and "reageert niet" in r.json()["detail"]["message"]
    assert len((await client.get(API, headers=headers)).json()["calendars"]) == before


async def test_gewone_gebruiker_niet_in_het_eigen_netwerk(client, admin, bron):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    bron["tekst"] = subscriptions.SubscribeError("Een adres in het eigen netwerk kan alleen ...")
    r = await client.post(f"{API}/takeover", json={"url": OUD}, headers=eva)
    assert r.status_code == 422
    assert bron["vragen"] == [(OUD, False)]
    # Een andermans agenda kies je niet
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    bron["tekst"] = feed(("a@los", "20261205T080000Z", "Training"))
    body = {"url": OUD, "calendar_id": cal["id"]}
    assert (await client.post(f"{API}/takeover", json=body, headers=eva)).status_code == 404


def test_slug():
    assert agenda_takeover.slug_of("Agenda Jonas") == "agenda-jonas"
    assert agenda_takeover.slug_of("Één été!") == "een-ete"
    assert agenda_takeover.slug_of("!!!") == "agenda"


async def test_console(settings, bron):
    async with maker(settings)() as session:
        await create_user(session, "jonas@example.nl")
        await session.commit()
    name, result = await agenda_takeover.takeover_cli(settings, " Jonas@Example.nl", OUD, None)
    assert name == "Agenda" and result.added == 2
    assert bron["vragen"] == [(OUD, True)]  # de console mag in het eigen netwerk
    with pytest.raises(agenda_takeover.TakeoverError):
        await agenda_takeover.takeover_cli(settings, "niemand@x.nl", OUD, None)


def test_cli_commando(monkeypatch, capsys):
    seen = []
    monkeypatch.setattr(cli, "_agenda_import", lambda *a: seen.append(a[1:]) or 0)
    assert cli.main(["agenda-import", "jonas@example.nl", OUD, "--agenda", "Sport"]) == 0
    assert seen == [("jonas@example.nl", OUD, "Sport")]
