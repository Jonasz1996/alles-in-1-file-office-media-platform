"""Agenda en contacten: de eigen CalDAV/CardDAV-server (routers/caldav.py en app/ical.py)."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from app import ical
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

ME = "jonas@example.nl"
CAL = f"/remote.php/dav/calendars/{ME}/"
BOOK = f"/remote.php/dav/addressbooks/users/{ME}/"

EVENT = (
    "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\n"
    "BEGIN:VTIMEZONE\r\nTZID:Europe/Brussels\r\nEND:VTIMEZONE\r\n"
    "BEGIN:VEVENT\r\nUID:afspraak-1\r\nSUMMARY:Tandarts\\, controle\r\n"
    "DTSTART;TZID=Europe/Brussels:20261201T100000\r\n"
    "DTEND;TZID=Europe/Brussels:20261201T103000\r\n"
    "END:VEVENT\r\nEND:VCALENDAR\r\n"
)
CARD = "BEGIN:VCARD\r\nVERSION:3.0\r\nUID:contact-1\r\nFN:Ines Peeters\r\nEND:VCARD\r\n"


def hrefs(text: str) -> list[str]:
    return re.findall(r"<d:href>([^<]*)</d:href>", text)


def token_of(text: str) -> str:
    return re.search(r"<d:sync-token>([^<]*)</d:sync-token>", text).group(1)


def test_parser():
    p = ical.parse_calendar(EVENT)
    assert p.uid == "afspraak-1" and p.component == "VEVENT"
    assert p.summary == "Tandarts, controle"
    assert p.starts_at == datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    assert p.ends_at == datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    allday = ical.parse_calendar(
        "BEGIN:VCALENDAR\nBEGIN:VTODO\nUID:x\nDTSTART;VALUE=DATE:20261224\n"
        "SUMMARY:Lang\n  vervolg\nEND:VTODO\nEND:VCALENDAR\n"
    )
    assert allday.component == "VTODO" and allday.summary == "Lang vervolg"
    assert (allday.ends_at - allday.starts_at).days == 1
    assert ical.parse_vcard(CARD).summary == "Ines Peeters"
    assert ical.looks_like(EVENT, "calendar") and not ical.looks_like(CARD, "calendar")


async def test_ontdekken_en_aanmelden(client, admin):
    headers, _ = admin
    h = await app_password(client, headers)
    r = await client.request("PROPFIND", "/.well-known/caldav")
    assert r.status_code == 301 and r.headers["location"] == "/remote.php/dav/"
    assert (await client.request("PROPFIND", CAL)).status_code == 401
    r = await client.request("PROPFIND", "/remote.php/dav/", headers={**h, "Depth": "0"})
    assert r.status_code == 207 and "current-user-principal" in r.text
    principal = f"/remote.php/dav/principals/users/{ME}/"
    assert principal in r.text
    r = await client.request("PROPFIND", principal, headers={**h, "Depth": "0"})
    assert r.status_code == 207 and "calendar-home-set" in r.text and CAL in r.text
    # De eerste keer staat er een agenda en een adresboek klaar
    r = await client.request("PROPFIND", CAL, headers={**h, "Depth": "1"})
    assert f"{CAL}persoonlijk/" in hrefs(r.text)
    r = await client.request("PROPFIND", BOOK, headers={**h, "Depth": "1"})
    assert f"{BOOK}contacten/" in hrefs(r.text)
    # Van een ander: nee
    other = "/remote.php/dav/calendars/iemand@example.nl/"
    assert (await client.request("PROPFIND", other, headers=h)).status_code == 403


async def test_afspraak_bewaren_en_synchroniseren(client, admin):
    headers, _ = admin
    h = await app_password(client, headers)
    home = f"{CAL}persoonlijk/"
    sync = (
        '<?xml version="1.0"?><d:sync-collection xmlns:d="DAV:"><d:sync-token>{}</d:sync-token>'
        "<d:sync-level>1</d:sync-level><d:prop><d:getetag/></d:prop></d:sync-collection>"
    )
    r = await client.request("REPORT", home, headers=h, content=sync.format(""))
    assert r.status_code == 207 and hrefs(r.text) == []
    start = token_of(r.text)

    url = home + "afspraak-1.ics"
    r = await client.put(url, content=EVENT, headers={**h, "If-None-Match": "*"})
    assert r.status_code == 201, r.text
    etag = r.headers["etag"]
    # Nog eens met If-None-Match: bestaat al
    r = await client.put(url, content=EVENT, headers={**h, "If-None-Match": "*"})
    assert r.status_code == 412
    # Hetzelfde UID onder een andere naam: nee
    r = await client.put(home + "ander.ics", content=EVENT, headers=h)
    assert r.status_code == 409 and "no-uid-conflict" in r.text
    # Geen agenda-item
    assert (await client.put(home + "x.ics", content=CARD, headers=h)).status_code == 415

    r = await client.get(url, headers=h)
    assert r.status_code == 200 and r.text == EVENT and r.headers["etag"] == etag

    changed = EVENT.replace("Tandarts", "Kapper")
    assert (
        await client.put(url, content=changed, headers={**h, "If-Match": '"oud"'})
    ).status_code == 412
    r = await client.put(url, content=changed, headers={**h, "If-Match": etag})
    assert r.status_code == 204

    r = await client.request("REPORT", home, headers=h, content=sync.format(start))
    assert hrefs(r.text) == [url]
    after_put = token_of(r.text)

    multiget = (
        '<?xml version="1.0"?><c:calendar-multiget xmlns:d="DAV:" '
        'xmlns:c="urn:ietf:params:xml:ns:caldav"><d:prop><d:getetag/><c:calendar-data/>'
        f"</d:prop><d:href>{url}</d:href><d:href>{home}weg.ics</d:href></c:calendar-multiget>"
    )
    r = await client.request("REPORT", home, headers=h, content=multiget)
    assert "Kapper" in r.text and "404 Not Found" in r.text

    assert (await client.delete(url, headers=h)).status_code == 204
    assert (await client.get(url, headers=h)).status_code == 404
    r = await client.request("REPORT", home, headers=h, content=sync.format(after_put))
    assert hrefs(r.text) == [url] and "404 Not Found" in r.text
    # Een token uit de toekomst
    r = await client.request("REPORT", home, headers=h, content=sync.format(start + "99"))
    assert r.status_code == 403 and "valid-sync-token" in r.text


async def test_agenda_maken_en_contact(client, admin):
    headers, _ = admin
    h = await app_password(client, headers)
    body = (
        '<?xml version="1.0"?><c:mkcalendar xmlns:d="DAV:" '
        'xmlns:c="urn:ietf:params:xml:ns:caldav"><d:set><d:prop>'
        "<d:displayname>Werk</d:displayname></d:prop></d:set></c:mkcalendar>"
    )
    r = await client.request("MKCALENDAR", f"{CAL}werk/", headers=h, content=body)
    assert r.status_code == 201, r.text
    r = await client.request("PROPFIND", f"{CAL}werk/", headers={**h, "Depth": "0"})
    assert "Werk" in r.text and "getctag" in r.text
    assert (await client.delete(f"{CAL}werk/", headers=h)).status_code == 204
    assert (await client.request("PROPFIND", f"{CAL}werk/", headers=h)).status_code == 404

    url = f"{BOOK}contacten/ines.vcf"
    assert (await client.put(url, content=CARD, headers=h)).status_code == 201
    assert (await client.put(url, content=EVENT, headers=h)).status_code == 415
    r = await client.request("PROPFIND", f"{BOOK}contacten/", headers={**h, "Depth": "1"})
    assert url in hrefs(r.text)


async def test_lezen_in_de_web_app(client, admin):
    headers, _ = admin
    h = await app_password(client, headers)
    home = f"{CAL}persoonlijk/"
    allday = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:kerst\r\nSUMMARY:Kerst\r\n"
        "DTSTART;VALUE=DATE:20261225\r\nRRULE:FREQ=YEARLY\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    assert (await client.put(home + "a.ics", content=EVENT, headers=h)).status_code == 201
    assert (await client.put(home + "k.ics", content=allday, headers=h)).status_code == 201
    card = CARD.replace(
        "END:VCARD", "item1.EMAIL;TYPE=home:ines@voorbeeld.nl\r\nTEL:+32 470\r\nEND:VCARD"
    )
    assert (await client.put(f"{BOOK}contacten/i.vcf", content=card, headers=h)).status_code == 201

    r = await client.get("/api/v1/agenda", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["calendars"][0]["items"] == 2 and body["addressbooks"][0]["items"] == 1
    assert body["caldav"] == CAL and body["login"] == ME

    r = await client.get(
        "/api/v1/agenda/events",
        params={"start": "2026-12-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    first, xmas = r.json()
    assert first["summary"] == "Tandarts, controle" and not first["all_day"]
    assert xmas["all_day"] and xmas["repeats"]
    r = await client.get(
        "/api/v1/agenda/events",
        params={"start": "2026-01-01T00:00:00Z", "end": "2027-01-01T00:00:00Z"},
        headers=headers,
    )
    assert r.status_code == 422

    [c] = (
        await client.get("/api/v1/agenda/contacts", params={"q": "ines"}, headers=headers)
    ).json()
    assert c["name"] == "Ines Peeters" and c["emails"] == ["ines@voorbeeld.nl"]
    assert c["phones"] == ["+32 470"]
    assert (await client.get("/api/v1/agenda/contacts?q=zz", headers=headers)).json() == []
