"""Verjaardagen uit de contacten (BACKLOG punt 51): GET /api/v1/agenda/events?birthdays=true."""

from __future__ import annotations

import pytest

from app.routers.agenda import birthday_of
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

ME = "jonas@example.nl"
BOOK = f"/remote.php/dav/addressbooks/users/{ME}/contacten/"


def vcard(uid: str, name: str, bday: str | None) -> str:
    line = f"BDAY:{bday}\r\n" if bday else ""
    return f"BEGIN:VCARD\r\nVERSION:3.0\r\nUID:{uid}\r\nFN:{name}\r\n{line}END:VCARD\r\n"


def test_bday_lezen():
    assert birthday_of(vcard("a", "A", "19900707")) == (1990, 7, 7)
    assert birthday_of(vcard("a", "A", "1990-07-07")) == (1990, 7, 7)
    assert birthday_of(vcard("a", "A", "--0707")) == (None, 7, 7)
    assert birthday_of(vcard("a", "A", "--07-07")) == (None, 7, 7)
    assert birthday_of(vcard("a", "A", "1604-07-07")) == (None, 7, 7)
    assert birthday_of(vcard("a", "A", "1990-07-07T00:00:00Z")) == (1990, 7, 7)
    assert birthday_of("BEGIN:VCARD\r\nitem1.BDAY;VALUE=date:2001-02-03\r\nEND:VCARD") == (
        2001, 2, 3
    )  # fmt: skip
    assert birthday_of(vcard("a", "A", "gisteren")) is None
    assert birthday_of(vcard("a", "A", "19901307")) is None
    assert birthday_of(vcard("a", "A", None)) is None


async def test_in_de_maand(client, admin):
    headers, _ = admin
    dav = await app_password(client, headers)
    for uid, name, bday in (
        ("eva", "Eva", "19900707"),
        ("bram", "Bram", "--07-20"),
        ("schrikkel", "Sam", "2000-02-29"),
        ("geen", "Geen", None),
    ):
        r = await client.put(f"{BOOK}{uid}.vcf", content=vcard(uid, name, bday), headers=dav)
        assert r.status_code == 201, r.text

    async def month(start: str, end: str, **extra) -> list[dict]:
        params = {"start": start, "end": end, **extra}
        r = await client.get("/api/v1/agenda/events", params=params, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()

    # Zonder de vlag: geen verjaardagen
    assert await month("2026-07-01T00:00:00Z", "2026-08-01T00:00:00Z") == []
    july = await month("2026-07-01T00:00:00Z", "2026-08-01T00:00:00Z", birthdays="true")
    assert [(e["summary"], e["starts_at"][:10], e["age"]) for e in july] == [
        ("Eva", "2026-07-07", 36),
        ("Bram", "2026-07-20", None),
    ]
    assert all(e["component"] == "BDAY" and e["all_day"] for e in july)
    # 29 februari: in een gewoon jaar op de 28e
    feb = await month("2027-02-01T00:00:00Z", "2027-03-01T00:00:00Z", birthdays="true")
    assert [(e["summary"], e["starts_at"][:10], e["age"]) for e in feb] == [
        ("Sam", "2027-02-28", 27)
    ]
    feb = await month("2028-02-01T00:00:00Z", "2028-03-01T00:00:00Z", birthdays="true")
    assert [e["starts_at"][:10] for e in feb] == ["2028-02-29"]
    # Over de jaargrens en voor de geboorte
    assert await month("1989-07-01T00:00:00Z", "1989-08-01T00:00:00Z", birthdays="true") == [
        {**july[1], "starts_at": "1989-07-20T00:00:00Z", "ends_at": "1989-07-21T00:00:00Z"}
    ]
