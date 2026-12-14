"""Afvalkalender (plugin afvalkalender): app/afval.py en /api/v1/afval."""

from __future__ import annotations

import uuid
from datetime import date

import pytest

from app import afval, plugins, reminders, subscriptions
from app.main import app
from app.plugins import runtime
from tests.factories import code_of

pytestmark = pytest.mark.anyio

ZIP = "9506-41018"
ZIP_ANDER = "9506-41019"
STREET = "https://data.vlaanderen.be/id/straatnaam-12345"


def ophalingen(*rows: tuple[str, str], replaced: str | None = None) -> dict:
    items = [
        {
            "timestamp": ts,
            "type": "collection",
            "fraction": {"id": kind, "name": {"nl": kind, "fr": kind + " FR"}, "color": "#ccc"},
        }
        for ts, kind in rows
    ]
    if replaced:
        items.append(
            {
                "timestamp": replaced,
                "type": "collection",
                "fraction": {"name": {"nl": "Vervangen"}},
                "exception": {"replacedBy": {"timestamp": "x"}},
            }
        )
    items.append({"timestamp": "2026-12-20T00:00:00.000Z", "type": "event", "event": {}})
    return {"items": items}


@pytest.fixture
def api(monkeypatch):
    """Een nagemaakte recycleapp.be: antwoorden per pad, elke vraag telt."""
    state: dict = {
        # 9506 heeft meer regels (deelgemeenten); de straat zit in de tweede
        "zipcodes": {
            "items": [
                {"id": ZIP_ANDER, "code": "9506", "names": [{"nl": "Grimminge"}]},
                {"id": ZIP, "code": "9506", "names": [{"nl": "Schendelbeke"}, {"nl": "Idegem"}]},
            ]
        },
        "streets": {
            ZIP_ANDER: {"items": []},
            ZIP: {"items": [{"id": STREET, "name": "Burgemeester Van Liefferingestraat"}]},
        },
        "collections": ophalingen(
            ("2026-12-09T00:00:00.000Z", "Restafval"),
            ("2026-12-15T23:00:00.000Z", "PMD"),
            replaced="2026-12-12T00:00:00.000Z",
        ),
        "vragen": [],
    }

    async def get(path, params, method="GET"):
        state["vragen"].append((method, path, params))
        answer = state[path]
        if path == "streets" and isinstance(answer, dict) and "items" not in answer:
            answer = answer[params["zipcodes"]]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(afval, "_get", get)
    return state


@pytest.fixture
async def rt(client, settings):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_ics_hele_dag_categorie_en_herinnering_om_18_uur():
    rows = afval.collections_from(
        ophalingen(
            ("2026-12-09T00:00:00.000Z", "Restafval"),
            ("2026-12-15T23:00:00.000Z", "PMD"),
            replaced="2026-12-12T00:00:00.000Z",
        )
    )
    # 23:00Z is in België al de volgende dag; vervangen en events tellen niet
    assert rows == [(date(2026, 12, 9), "Restafval"), (date(2026, 12, 16), "PMD")]
    text = afval.build_ics(rows)
    assert "DTSTART;VALUE=DATE:20261209\r\n" in text and "DTEND;VALUE=DATE:20261210" in text
    assert "CATEGORIES:Restafval" in text and "SUMMARY:PMD" in text
    # 18:00 in Brussel de avond ervoor = 17:00 UTC in de winter
    assert "TRIGGER;VALUE=DATE-TIME:20261208T170000Z" in text
    # Steeds dezelfde tekst: verversen geeft dezelfde etag
    assert text == afval.build_ics(rows)
    # Herinnering 7 uur voor het begin (00:00 UTC), binnen MAX_LEAD
    lead = reminders.lead_of(
        text.split("BEGIN:VEVENT")[1], afval.datetime(2026, 12, 9, tzinfo=afval.UTC)
    )
    assert lead == afval.timedelta(hours=7)


def test_adres_heen_en_terug():
    url = afval.make_url(ZIP, STREET, "12A")
    assert subscriptions.plugin_scheme(url) == "afval"
    assert subscriptions.plugin_scheme("https://x.org/a.ics") is None
    assert afval.parse_url(url) == {"zip": ZIP, "street": STREET, "nr": "12A"}
    assert afval.parse_url("afval:iets?zip=1") is None


async def test_zoeken_toevoegen_en_verversen(client, admin, settings, api, rt):
    headers, _ = admin
    r = await client.get("/api/v1/afval/postcodes", params={"q": "9506"}, headers=headers)
    assert r.status_code == 200 and r.json() == [
        {"id": ZIP_ANDER, "code": "9506", "name": "Grimminge"},
        {"id": ZIP, "code": "9506", "name": "Schendelbeke, Idegem"},
    ]
    # Straten in alle deelgemeenten, met de regel waar ze bij horen
    r = await client.get(
        "/api/v1/afval/straten", params={"postcode": "9506", "q": "burgemeester"}, headers=headers
    )
    assert r.json() == [
        {
            "id": STREET,
            "name": "Burgemeester Van Liefferingestraat",
            "zipcode_id": ZIP,
            "city": "Schendelbeke, Idegem",
        }
    ]
    assert [v[2].get("zipcodes") for v in api["vragen"] if v[1] == "streets"] == [ZIP_ANDER, ZIP]
    assert api["vragen"][-1][0] == "POST"

    r = await client.post(
        "/api/v1/afval",
        json={"zipcode_id": ZIP, "street_id": STREET, "house_number": "12", "name": "Afval thuis"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    sub = r.json()
    assert sub["name"] == "Afval thuis" and sub["items"] == 2
    assert sub["refresh_minutes"] == 24 * 60 and sub["color"] == "#2e7d32"
    assert sub["source_url"].startswith("afval:recycleapp?")
    # Webcheck 14/12: hetzelfde adres nog eens gaf alles dubbel in de agenda
    again = await client.post(
        "/api/v1/afval",
        json={"zipcode_id": ZIP, "street_id": STREET, "house_number": "12"},
        headers=headers,
    )
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "agenda_subscription_exists"
    assert again.json()["detail"]["params"]["name"] == "Afval thuis"
    params = api["vragen"][-1][2]
    assert (params["zipcodeId"], params["streetId"], params["houseNumber"]) == (ZIP, STREET, "12")
    # Zoals de Home Assistant-bron: vanaf vandaag, zonder eigen paginagrootte
    assert (
        "size" not in params
        and params["fromDate"] == afval.datetime.now(afval.ZONE).date().isoformat()
    )

    events = (
        await client.get(
            "/api/v1/agenda/events",
            params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-31T00:00:00Z"},
            headers=headers,
        )
    ).json()
    assert [(e["summary"], e["all_day"]) for e in events] == [("Restafval", True), ("PMD", True)]

    # Verversen via de gewone knop
    api["collections"] = ophalingen(("2026-12-23T00:00:00.000Z", "GFT"))
    r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
    assert r.status_code == 200 and r.json()["items"] == 1

    # Plugin uit: de oude inhoud blijft, de reden staat erbij
    monkey = plugins._is_on

    def uit(state, plugin_id):
        return plugin_id != "afvalkalender" and monkey(state, plugin_id)

    plugins._is_on = uit
    try:
        r = await client.post(f"/api/v1/agenda/collections/{sub['id']}/refresh", headers=headers)
        assert r.status_code == 422 and "staat uit" in r.json()["detail"]["message"]
    finally:
        plugins._is_on = monkey


async def test_onbekend_adres_bewaart_niets(client, admin, api, rt):
    headers, _ = admin
    api["collections"] = {"items": []}
    r = await client.post(
        "/api/v1/afval",
        json={"zipcode_id": ZIP, "street_id": STREET, "house_number": "999"},
        headers=headers,
    )
    assert r.status_code == 422 and code_of(r) == "agenda_subscribe_failed"
    cals = (await client.get("/api/v1/agenda", headers=headers)).json()["calendars"]
    assert [c["name"] for c in cals] == ["Persoonlijk"]

    api["zipcodes"] = subscriptions.SubscribeError("recycleapp.be reageert niet")
    r = await client.get("/api/v1/afval/postcodes", params={"q": "9506"}, headers=headers)
    assert r.status_code == 502 and code_of(r) == "afval_bron"


async def test_een_gewoon_abonnement_kan_geen_afval_adres_zijn(client, admin):
    headers, _ = admin
    r = await client.post(
        "/api/v1/agenda/subscriptions",
        json={"url": afval.make_url(ZIP, STREET, "1")},
        headers=headers,
    )
    assert r.status_code == 422


async def test_onverwachte_fout_geeft_reden_en_laat_niets_staan(
    client, admin, api, rt, monkeypatch
):
    headers, _ = admin

    monkeypatch.setattr(subscriptions, "refresh", _raise)
    r = await client.post(
        "/api/v1/afval",
        json={"zipcode_id": ZIP, "street_id": STREET, "house_number": "22"},
        headers=headers,
    )
    assert r.status_code == 422 and "RuntimeError: kapot" in r.json()["detail"]["message"]
    cals = (await client.get("/api/v1/agenda", headers=headers)).json()["calendars"]
    assert [c["name"] for c in cals] == ["Persoonlijk"]


async def _raise(*args, **kwargs):
    raise RuntimeError("kapot")


async def test_mislukte_poging_in_beheer_opnieuw_en_opruimen(client, admin, settings, api, rt):
    """Bugfixronde 1 van 8/12 (Beheer → Beveiliging): een half abonnement van vóór 8-12 (toevoegen
    mislukte onverwacht, het abonnement bleef staan en gaf elke dag een fout van recycleapp.be).
    De beheerder ziet de bron als afvalkalender en "mislukte poging", kan opnieuw proberen
    (fout blijft in refresh_error, geen foutcode) en de mislukte pogingen opruimen."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.db import get_engine
    from app.models import DavCollection

    headers, _ = admin
    url = "/api/v1/admin/agenda/subscriptions"
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    async with async_sessionmaker(get_engine(settings), expire_on_commit=False)() as s:
        for nr in ("12", "13"):
            s.add(
                DavCollection(
                    owner_id=uuid.UUID(me["id"]),
                    kind="calendar",
                    slug=f"afval-oud-{nr}",
                    name=f"Afvalkalender {nr}",
                    components="VEVENT",
                    seq=0,
                    source_url=afval.make_url(ZIP_ANDER, STREET, nr),
                    refresh_error="recycleapp.be gaf 400: Invalid street",
                    refresh_minutes=24 * 60,
                )
            )
        await s.commit()

    page = (await client.get(url, headers=headers)).json()
    assert (page["failing"], page["stale"]) == (2, 2)
    first = page["subscriptions"][0]
    assert first["plugin"] == "afval" and first["stale"] is True and first["items"] == 0

    # Opnieuw proberen terwijl recycleapp.be nog steeds weigert: 200, de nieuwe reden erin
    api["collections"] = subscriptions.SubscribeError("recycleapp.be gaf 400: Invalid street")
    r = await client.post(f"{url}/{first['id']}/refresh", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["stale"] is True and r.json()["refresh_error"].startswith("recycleapp.be gaf")

    # Nu lukt het: de eerste is geen mislukte poging meer
    api["collections"] = ophalingen(("2026-12-23T00:00:00.000Z", "GFT"))
    r = await client.post(f"{url}/{first['id']}/refresh", headers=headers)
    assert r.status_code == 200, r.text
    assert (r.json()["stale"], r.json()["refresh_error"], r.json()["items"]) == (False, None, 1)

    # Opruimen: alleen de mislukte poging gaat weg
    r = await client.post(f"{url}/cleanup", headers=headers)
    assert r.status_code == 200 and r.json() == {"removed": 1}
    page = (await client.get(url, headers=headers)).json()
    assert [s["id"] for s in page["subscriptions"]] == [first["id"]]
    assert (page["failing"], page["stale"]) == (0, 0)
    assert (await client.post(f"{url}/cleanup", headers=headers)).json() == {"removed": 0}
    missing = "00000000-0000-0000-0000-000000000000"
    assert (await client.post(f"{url}/{missing}/refresh", headers=headers)).status_code == 404
