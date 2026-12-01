"""Zoeken in de agenda (BACKLOG punt 58): GET /api/v1/agenda/search."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

ME = "jonas@example.nl"
CAL = f"/remote.php/dav/calendars/{ME}/persoonlijk/"


def ics(uid: str, start: datetime, summary: str, extra: str = "") -> str:
    at = start.strftime("%Y%m%dT%H%M%SZ")
    end = (start + timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ")
    return (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\nBEGIN:VEVENT\r\n"
        f"UID:{uid}\r\nDTSTART:{at}\r\nDTEND:{end}\r\nSUMMARY:{summary}\r\n{extra}"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )


async def test_op_titel_en_plaats(client, admin):
    headers, _ = admin
    dav = await app_password(client, headers)
    now = datetime.now(UTC).replace(microsecond=0)
    items = {
        "tand1": ics("tand1", now - timedelta(days=200), "Tandarts"),
        "tand2": ics("tand2", now + timedelta(days=30), "tandarts controle"),
        "tand3": ics("tand3", now + timedelta(days=3), "Controle",
                     "LOCATION:Tandartspraktijk Gent\r\n"),
        "oud": ics("oud", now - timedelta(days=10), "Tandarts (weg)"),
        # Alleen in de beschrijving: telt niet
        "besch": ics("besch", now, "Overleg", "DESCRIPTION:daarna naar de tandarts\r\n"),
    }  # fmt: skip
    for uid, data in items.items():
        r = await client.put(f"{CAL}{uid}.ics", content=data, headers=dav)
        assert r.status_code == 201, r.text
    r = await client.delete(f"{CAL}oud.ics", headers=dav)
    assert r.status_code == 204
    r = await client.post(
        "/api/v1/agenda/tasks",
        json={
            "calendar_id": (await client.get("/api/v1/agenda", headers=headers)).json()[
                "calendars"
            ][0]["id"],
            "summary": "Tandarts bellen",
            "due": (now + timedelta(days=1)).date().isoformat(),
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text

    r = await client.get("/api/v1/agenda/search", params={"q": "TANDARTS"}, headers=headers)
    assert r.status_code == 200, r.text
    hits = r.json()
    # Eerst wat komt (vroegste eerst), dan wat voorbij is
    assert [h["summary"] for h in hits] == [
        "Tandarts bellen", "Controle", "tandarts controle", "Tandarts"
    ]  # fmt: skip
    assert hits[0]["component"] == "VTODO"
    assert hits[1]["location"] == "Tandartspraktijk Gent"

    r = await client.get("/api/v1/agenda/search", params={"q": "100%"}, headers=headers)
    assert r.json() == []
    r = await client.get("/api/v1/agenda/search", params={"q": "t"}, headers=headers)
    assert r.status_code == 422
    r = await client.get("/api/v1/agenda/search", params={"q": "  t "}, headers=headers)
    assert r.status_code == 422
