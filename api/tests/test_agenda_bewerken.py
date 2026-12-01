"""Afspraken maken, wijzigen en verwijderen in de web-app (BACKLOG punt 17; routers/agenda.py
en app/ical.py), en dat een agenda-app (CalDAV) ze daarna ziet."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app import ical
from tests.factories import code_of
from tests.test_caldav import CAL, EVENT, ME
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio
API = "/api/v1/agenda"


def test_schrijven_en_wijzigen():
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    text = ical.build_event(
        "u-1",
        "Eten, met; Ines",
        datetime(2026, 12, 3, 18, tzinfo=UTC),
        datetime(2026, 12, 3, 20, tzinfo=UTC),
        location="Gent",
        description="Lijn 1\nLijn 2 " + "x" * 120,
        now=now,
    )
    assert all(len(line.encode()) <= 75 for line in text.split("\r\n"))
    p = ical.parse_calendar(text)
    assert p.uid == "u-1" and p.summary == "Eten, met; Ines"
    assert p.starts_at == datetime(2026, 12, 3, 18, tzinfo=UTC)
    assert ical.event_text(text)["description"] == "Lijn 1\nLijn 2 " + "x" * 120

    # Een afspraak van een app: de VTIMEZONE, het UID en een herinnering blijven staan
    met_alarm = EVENT.replace(
        "END:VEVENT", "SEQUENCE:2\r\nBEGIN:VALARM\r\nACTION:DISPLAY\r\nEND:VALARM\r\nEND:VEVENT"
    )
    edited = ical.edit_event(
        met_alarm,
        "Tandarts",
        datetime(2026, 12, 2, tzinfo=UTC),
        datetime(2026, 12, 4, tzinfo=UTC),
        all_day=True,
        now=now,
    )
    p = ical.parse_calendar(edited)
    assert p.uid == "afspraak-1" and p.summary == "Tandarts"
    assert p.starts_at == datetime(2026, 12, 2, tzinfo=UTC)
    assert p.ends_at == datetime(2026, 12, 4, tzinfo=UTC)
    assert "BEGIN:VTIMEZONE" in edited and "ACTION:DISPLAY" in edited
    assert "SEQUENCE:3" in edited and edited.count("DTSTART") == 1
    assert "TZID=Europe/Brussels:20261201" not in edited
    with pytest.raises(ValueError):
        ical.edit_event(EVENT.replace("VEVENT", "VTODO"), "x", now, now)


async def test_maken_wijzigen_verwijderen(client, admin):
    headers, _ = admin
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    body = {
        "calendar_id": cal["id"],
        "summary": "Verjaardag Ines",
        "start": "2026-12-05T00:00:00+01:00",
        "end": "2026-12-06T00:00:00+01:00",
        "all_day": True,
        "location": "Thuis",
    }
    r = await client.post(f"{API}/events", json=body, headers=headers)
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["all_day"] and made["editable"] and made["location"] == "Thuis"
    assert made["starts_at"].startswith("2026-12-05")

    # Een agenda-app ziet hem via CalDAV
    h = await app_password(client, headers)
    r = await client.request("PROPFIND", f"{CAL}persoonlijk/", headers={**h, "Depth": "1"})
    assert "Verjaardag Ines" not in r.text  # alleen de namen; de inhoud komt met GET
    ics = [x for x in r.text.split("<d:href>") if ".ics" in x]
    assert len(ics) == 1

    # Wijzigen met de etag; met een oude etag: 409
    changed = {**body, "summary": "Feest Ines", "all_day": False}
    changed |= {"start": "2026-12-05T19:00:00+01:00", "end": "2026-12-05T23:00:00+01:00"}
    r = await client.put(
        f"{API}/events/{made['id']}", json=changed, headers={**headers, "If-Match": made["etag"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["summary"] == "Feest Ines" and not r.json()["all_day"]
    assert r.json()["starts_at"] == "2026-12-05T18:00:00Z"
    r = await client.put(
        f"{API}/events/{made['id']}", json=changed, headers={**headers, "If-Match": made["etag"]}
    )
    assert r.status_code == 409 and code_of(r) == "agenda_changed"
    fresh = (await client.get(f"{API}/events/{made['id']}", headers=headers)).json()

    r = await client.delete(
        f"{API}/events/{made['id']}", headers={**headers, "If-Match": fresh["etag"]}
    )
    assert r.status_code == 204
    assert (await client.get(f"{API}/events/{made['id']}", headers=headers)).status_code == 404


async def test_herhaling_en_fouten(client, admin):
    headers, _ = admin
    h = await app_password(client, headers)
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    xmas = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nUID:kerst\r\nSUMMARY:Kerst\r\n"
        "DTSTART;VALUE=DATE:20261225\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    url = f"{CAL}persoonlijk/kerst.ics"
    assert (await client.put(url, content=xmas, headers=h)).status_code == 201
    r = await client.get(
        f"{API}/events",
        params={"start": "2026-12-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
        headers=headers,
    )
    [event] = r.json()
    detail = (await client.get(f"{API}/events/{event['id']}", headers=headers)).json()
    assert detail["repeats"] and not detail["editable"]
    body = {
        "calendar_id": cal["id"],
        "summary": "Kerst",
        "start": "2026-12-25T00:00:00Z",
        "end": "2026-12-26T00:00:00Z",
        "all_day": True,
    }
    r = await client.put(f"{API}/events/{event['id']}", json=body, headers=headers)
    assert r.status_code == 409 and code_of(r) == "agenda_repeats"

    bad = {**body, "end": "2026-12-24T00:00:00Z"}
    assert (await client.post(f"{API}/events", json=bad, headers=headers)).status_code == 422
    naive = {**body, "start": "2026-12-25T00:00:00"}
    assert (await client.post(f"{API}/events", json=naive, headers=headers)).status_code == 422
    other = {**body, "calendar_id": "00000000-0000-0000-0000-000000000000"}
    assert (await client.post(f"{API}/events", json=other, headers=headers)).status_code == 404
    assert (await client.post(f"{API}/events", json=body)).status_code == 401


CARD_APP = (
    "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:c-app\r\nFN:Ines Peeters\r\nN:Peeters;Ines;;;\r\n"
    "item1.EMAIL;TYPE=INTERNET:oud@voorbeeld.nl\r\nitem1.X-ABLabel:werk\r\n"
    "ADR;TYPE=HOME:;;Kerkstraat 1;Gent;;9000;België\r\nPHOTO;ENCODING=b;TYPE=JPEG:AAAA\r\n"
    "END:VCARD\r\n"
)


def test_vcard_schrijven_en_wijzigen():
    now = datetime(2026, 11, 30, 12, tzinfo=UTC)
    card = ical.build_card("u-2", "Jan de Smet", ["jan@voorbeeld.nl"], ["+32 470 12"], "Club", now)
    assert ical.parse_vcard(card).summary == "Jan de Smet" and "N:Smet;Jan de;;;" in card
    edited = ical.edit_card(CARD_APP, "Ines Peeters-Bogaert", ["ines@voorbeeld.nl"], [], "", now)
    assert ical.parse_vcard(edited).uid == "c-app"
    assert "oud@voorbeeld.nl" not in edited and "EMAIL;TYPE=INTERNET:ines@voorbeeld.nl" in edited
    assert "Kerkstraat 1" in edited and "PHOTO;" in edited and "REV:20261130T120000Z" in edited
    with pytest.raises(ValueError):
        ical.edit_card("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", "x", [], [], "", now)


async def test_contacten_maken_wijzigen_verwijderen(client, admin):
    headers, _ = admin
    [book] = (await client.get(API, headers=headers)).json()["addressbooks"]
    body = {
        "addressbook_id": book["id"],
        "name": "  Jarno   Bogaert ",
        "emails": ["jarno@voorbeeld.nl", " "],
        "phones": ["+32 470 00 00 00"],
    }
    r = await client.post(f"{API}/contacts", json=body, headers=headers)
    assert r.status_code == 201, r.text
    made = r.json()
    assert made["name"] == "Jarno Bogaert" and made["emails"] == ["jarno@voorbeeld.nl"]
    assert made["phones"] == ["+32 470 00 00 00"] and made["org"] is None

    # Een app zag hem al (CardDAV) en voegt een adres toe; de web-app laat dat staan
    h = await app_password(client, headers)
    book_url = f"/remote.php/dav/addressbooks/users/{ME}/contacten/"
    r = await client.request("PROPFIND", book_url, headers={**h, "Depth": "1"})
    [href] = [
        x.split("<")[0]
        for x in r.text.split("<d:href>")
        if x.startswith(book_url + "") and ".vcf" in x.split("<")[0]
    ]
    ics = (await client.get(href, headers=h)).text
    with_adr = ics.replace("END:VCARD", "ADR;TYPE=HOME:;;Dorp 2;Gent;;9000;\r\nEND:VCARD")
    r = await client.put(href, content=with_adr, headers={**h, "If-Match": "*"})
    assert r.status_code == 204, r.text

    fresh = (await client.get(f"{API}/contacts/{made['id']}", headers=headers)).json()
    changed = {**body, "name": "Jarno B.", "org": "Voetbal"}
    r = await client.put(
        f"{API}/contacts/{made['id']}", json=changed, headers={**headers, "If-Match": made["etag"]}
    )
    assert r.status_code == 409 and code_of(r) == "agenda_changed"
    r = await client.put(
        f"{API}/contacts/{made['id']}", json=changed, headers={**headers, "If-Match": fresh["etag"]}
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Jarno B." and r.json()["org"] == "Voetbal"
    assert "Dorp 2" in (await client.get(href, headers=h)).text

    gone = await client.delete(
        f"{API}/contacts/{made['id']}", headers={**headers, "If-Match": r.json()["etag"]}
    )
    assert gone.status_code == 204
    assert (await client.get(f"{API}/contacts/{made['id']}", headers=headers)).status_code == 404
    other = {**body, "addressbook_id": "00000000-0000-0000-0000-000000000000"}
    assert (await client.post(f"{API}/contacts", json=other, headers=headers)).status_code == 404
    empty = {**body, "name": "   "}
    assert (await client.post(f"{API}/contacts", json=empty, headers=headers)).status_code == 422


async def test_eerste_bezoek_twee_verzoeken_tegelijk(client, admin):
    """Bij het eerste bezoek aan /agenda vraagt de web-app het overzicht en de afspraken van de
    maand tegelijk; allebei maken ze de eerste agenda. Het tweede gaf 500 (gevonden door de
    browsertest van BACKLOG punt 29)."""
    import asyncio

    from tests.test_files import new_user

    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    params = {"start": "2026-12-01T00:00:00Z", "end": "2026-12-31T00:00:00Z"}
    results = await asyncio.gather(
        client.get(API, headers=eva),
        client.get(f"{API}/events", params=params, headers=eva),
        client.get(f"{API}/contacts", headers=eva),
        client.get(f"{API}/tasks", headers=eva),
    )
    assert [r.status_code for r in results] == [200, 200, 200, 200], [r.text for r in results]
    overview = (await client.get(API, headers=eva)).json()
    assert len(overview["calendars"]) == 1 and len(overview["addressbooks"]) == 1
