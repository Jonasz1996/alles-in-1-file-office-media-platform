"""Afvalkalender (plugin afvalkalender, docs/afvalkalender.md): de ophaaldagen van recycleapp.be
(Fost Plus) als agenda-abonnement.

Zoals de losse Agenda-app: postcode, straat en huisnummer kies je in de web-app; de ophaaldagen
komen als afspraken voor de hele dag, met de soort afval in SUMMARY en CATEGORIES en een
herinnering de avond ervoor om 18:00 (Belgische tijd). Het abonnement zelf is een gewone
DavCollection met source_url `afval:recycleapp?zip=…&street=…&nr=…`: app/subscriptions.py
ververst het (standaard één keer per dag) via de haak `agenda_source` hieronder, en de agenda
toont het met naam en kleur zoals elk abonnement. Plugin uit = de haak is weg, de oude inhoud
blijft staan.

De API (dezelfde als de app Recycle! en de website) wil de kop `x-consumer: recycleapp.be`; zonder
sleutel. Alleen dit vaste adres wordt opgehaald, hooguit `MAX_BYTES`.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
from zoneinfo import ZoneInfo

import httpx

from app import ical
from app.subscriptions import SubscribeError

API = "https://api.fostplus.be/recyclecms/public/v1"
HEADERS = {"x-consumer": "recycleapp.be", "Accept": "application/json", "User-Agent": ""}
TIMEOUT_S = 20.0
MAX_BYTES = 5_000_000
# Zoveel dagen vooruit, vanaf vandaag (zoals de losse app en de Home Assistant-bron; de API
# weigert of negeert andere vensters en een eigen paginagrootte)
DAYS_AHEAD = 180
ZONE = ZoneInfo("Europe/Brussels")
REMIND_AT = time(18, 0)
SCHEME = "afval"
log = logging.getLogger("platform.agenda")


def _nl(value: Any) -> str:
    """De Nederlandse naam uit {"nl": …, "fr": …}, een lijst daarvan of gewoon tekst."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        for v in value:
            name = _nl(v)
            if name:
                return name
        return ""
    if isinstance(value, dict):
        for key in ("nl", "en", "fr", "de"):
            if isinstance(value.get(key), str) and value[key]:
                return value[key]
    return ""


async def _get(path: str, params: dict[str, str], method: str = "GET") -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S, headers=HEADERS) as client:
            r = await client.request(method, f"{API}/{path}", params=params)
    except httpx.HTTPError as exc:
        raise SubscribeError("recycleapp.be reageert niet") from exc
    if r.status_code != 200:
        # De reden van de API mee (kort), zodat een fout in de web-app zegt wat er mis is
        reason = _reason(r)
        log.warning("recycleapp.be %s %s gaf %s: %s", method, path, r.status_code, r.text[:500])
        raise SubscribeError(
            f"recycleapp.be gaf {r.status_code}" + (f": {reason}" if reason else "")
        )
    if len(r.content) > MAX_BYTES:
        raise SubscribeError("Het antwoord van recycleapp.be is te groot")
    try:
        data = r.json()
    except ValueError as exc:
        raise SubscribeError("recycleapp.be gaf geen geldig antwoord") from exc
    if not isinstance(data, dict):
        raise SubscribeError("recycleapp.be gaf geen geldig antwoord")
    return data


def _reason(r: httpx.Response) -> str:
    try:
        data = r.json()
    except ValueError:
        return r.text.strip()[:120]
    if isinstance(data, dict):
        for key in ("message", "error", "detail"):
            if isinstance(data.get(key), str):
                return data[key][:120]
    return ""


def _items(data: dict[str, Any]) -> list[dict[str, Any]]:
    items = data.get("items")
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _all_nl(value: Any) -> list[str]:
    """Alle Nederlandse namen: een postcode met deelgemeenten (9506: Grimminge, Idegem, …,
    Schendelbeke) geeft er meer dan één."""
    if isinstance(value, list):
        return [n for v in value for n in _all_nl(v)]
    name = _nl(value)
    return [name] if name else []


async def zipcodes(q: str) -> list[dict[str, str]]:
    """Postcodes die op q lijken: [{id, code, name}], name = alle (deel)gemeenten. Eén postcode
    kan meer dan één regel hebben (bv. per deelgemeente)."""
    out = []
    for item in _items(await _get("zipcodes", {"q": q.strip()})):
        if not item.get("id") or item.get("available") is False:
            continue
        code = str(item.get("code") or "")
        names = _all_nl(item.get("names")) or _all_nl(item.get("name")) or _all_nl(item.get("city"))
        out.append({"id": str(item["id"]), "code": code, "name": ", ".join(dict.fromkeys(names))})
    return out[:50]


async def streets(zip_id: str, q: str) -> list[dict[str, str]]:
    """Straten in één postcode-regel die op q lijken: [{id, name}]."""
    data = await _get("streets", {"q": q.strip(), "zipcodes": zip_id}, method="POST")
    out = []
    for item in _items(data):
        if not item.get("id"):
            continue
        name = _nl(item.get("name")) or _nl(item.get("names"))
        out.append({"id": str(item["id"]), "name": name})
    return out[:50]


async def streets_in(postcode: str, q: str) -> list[dict[str, str]]:
    """Straten die op q lijken in ALLE regels van een postcode (alle deelgemeenten), elk met de
    postcode-regel waar ze bij horen: [{id, name, zipcode_id, city}]. Zo hoeft niemand eerst
    de juiste deelgemeente te kiezen."""
    code = postcode.strip()
    zips = [z for z in await zipcodes(code) if not z["code"] or z["code"] == code]
    out: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    last: SubscribeError | None = None
    for z in zips[:15]:
        try:
            found = await streets(z["id"], q)
        except SubscribeError as exc:
            last = exc
            continue
        for s in found:
            if (z["id"], s["id"]) in seen:
                continue
            seen.add((z["id"], s["id"]))
            out.append({**s, "zipcode_id": z["id"], "city": z["name"]})
    if not out and last is not None:
        raise last
    return out[:50]


def make_url(zip_id: str, street_id: str, number: str) -> str:
    return f"{SCHEME}:recycleapp?" + urlencode({"zip": zip_id, "street": street_id, "nr": number})


def parse_url(url: str) -> dict[str, str] | None:
    parts = urlsplit(url)
    if parts.scheme != SCHEME or parts.path != "recycleapp":
        return None
    q = {k: v[0] for k, v in parse_qs(parts.query).items() if v}
    if not q.get("zip") or not q.get("street") or not q.get("nr"):
        return None
    return q


def _day(timestamp: str) -> date | None:
    """De dag van een ophaling: de tijd in België (00:00Z en 23:00Z de dag ervoor geven allebei
    dezelfde dag)."""
    try:
        at = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if at.tzinfo is None:
        return at.date()
    local = at.astimezone(ZONE)
    # Een tijd net voor middernacht hoort bij de volgende dag
    return (local + timedelta(hours=2)).date() if local.hour >= 22 else local.date()


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "afval"


def collections_from(data: dict[str, Any]) -> list[tuple[date, str]]:
    """(dag, soort) per ophaling; vervangen ophalingen (exception.replacedBy) niet."""
    out: set[tuple[date, str]] = set()
    for item in _items(data):
        if item.get("type", "collection") != "collection":
            continue
        exception = item.get("exception")
        if isinstance(exception, dict) and exception.get("replacedBy"):
            continue
        day = _day(str(item.get("timestamp") or ""))
        fraction = item.get("fraction") if isinstance(item.get("fraction"), dict) else {}
        name = _nl(fraction.get("name")) if fraction else ""
        if day is None or not name:
            continue
        out.add((day, name))
    return sorted(out)


def _stamp(at: datetime) -> str:
    return at.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def build_ics(rows: list[tuple[date, str]], name: str = "Afvalkalender") -> str:
    """Eén VEVENT per ophaling, voor de hele dag, met een herinnering om 18:00 de avond ervoor.
    Alles hangt alleen af van dag en soort (ook DTSTAMP), zodat een ongewijzigde dag bij het
    verversen dezelfde etag houdt."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//alles-in-1//afvalkalender//NL",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{ical.escape(name)}",
    ]
    for day, kind in rows:
        uid = f"afval-{day:%Y%m%d}-{_slug(kind)}-{hashlib.sha1(kind.encode()).hexdigest()[:6]}"
        remind = datetime.combine(day - timedelta(days=1), REMIND_AT, tzinfo=ZONE)
        text = ical.escape(kind)
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@recycleapp",
            f"DTSTAMP:{day:%Y%m%d}T000000Z",
            f"DTSTART;VALUE=DATE:{day:%Y%m%d}",
            f"DTEND;VALUE=DATE:{day + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{text}",
            f"CATEGORIES:{text}",
            "TRANSP:TRANSPARENT",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:Morgen ophaling: {text}",
            f"TRIGGER;VALUE=DATE-TIME:{_stamp(remind)}",
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "".join(ical.fold(line) + "\r\n" for line in lines)


async def fetch_ics(zip_id: str, street_id: str, number: str, today: date | None = None) -> str:
    today = today or datetime.now(ZONE).date()
    data = await _get(
        "collections",
        {
            "zipcodeId": zip_id,
            "streetId": street_id,
            "houseNumber": number,
            "fromDate": today.isoformat(),
            "untilDate": (today + timedelta(days=DAYS_AHEAD)).isoformat(),
        },
    )
    rows = collections_from(data)
    if not rows:
        log.warning("recycleapp.be: geen ophaaldagen in %s", str(data)[:500])
        raise SubscribeError("recycleapp.be kent geen ophaaldagen voor dat adres")
    return build_ics(rows)


async def source(url: str) -> str | None:
    """Haak agenda_source: de iCal-tekst voor een afval:-adres, None voor een ander."""
    q = parse_url(url)
    if q is None:
        return None
    return await fetch_ics(q["zip"], q["street"], q["nr"])
