"""Het iCal-adres van een agenda (app/routers/agenda_feed.py, docs/agenda-plugin.md): zonder
inloggen, alleen met de juiste sleutel, met ETag/304, en weg bij een nieuwe sleutel of uitzetten."""

from __future__ import annotations

import logging

import pytest

from app.main import _hide

pytestmark = pytest.mark.anyio
API = "/api/v1/agenda"


async def _event(client, headers, cal_id: str, summary: str) -> None:
    body = {
        "calendar_id": cal_id,
        "summary": summary,
        "start": "2026-12-05T08:00:00+01:00",
        "end": "2026-12-05T10:00:00+01:00",
        "all_day": False,
    }
    r = await client.post(f"{API}/events", json=body, headers=headers)
    assert r.status_code == 201, r.text


async def test_feed_maken_lezen_en_intrekken(client, admin):
    headers, _ = admin
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    url = f"{API}/collections/{cal['id']}/feed"
    assert (await client.get(url, headers=headers)).json() == {"path": None}
    await _event(client, headers, cal["id"], "Training")

    path = (await client.post(url, headers=headers)).json()["path"]
    assert path.startswith("/ics/jonas/persoonlijk.ics?key=")
    assert (await client.get(url, headers=headers)).json() == {"path": path}

    # Zonder inloggen
    r = await client.get(path)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/calendar")
    assert r.text.startswith("BEGIN:VCALENDAR") and "SUMMARY:Training" in r.text
    etag = r.headers["etag"]
    assert (await client.get(path, headers={"If-None-Match": etag})).status_code == 304
    assert (await client.head(path)).status_code == 200

    # Een wijziging: een nieuwe ETag
    await _event(client, headers, cal["id"], "Zwemmen")
    r = await client.get(path, headers={"If-None-Match": etag})
    assert r.status_code == 200 and "SUMMARY:Zwemmen" in r.text

    # Verkeerde sleutel, geen sleutel, andere gebruiker of agenda: 404, zonder iets te zeggen
    base = path.split("?")[0]
    for wrong in (base, f"{base}?key=fout", path.replace("persoonlijk", "anders"),
                  path.replace("/jonas/", "/eva/"), path.replace(".ics", "")):  # fmt: skip
        assert (await client.get(wrong)).status_code == 404, wrong
    # Hoofdletters maken niet uit, en het hele e-mailadres werkt ook
    assert (await client.get(path.replace("/jonas/", "/Jonas/"))).status_code == 200
    assert (await client.get(path.replace("/jonas/", "/jonas@example.nl/"))).status_code == 200

    # Nieuwe sleutel: het oude adres werkt niet meer
    new = (await client.post(url, headers=headers)).json()["path"]
    assert new != path
    assert (await client.get(path)).status_code == 404
    assert (await client.get(new)).status_code == 200

    # Uitzetten
    assert (await client.delete(url, headers=headers)).status_code == 204
    assert (await client.get(new)).status_code == 404
    assert (await client.get(url, headers=headers)).json() == {"path": None}


async def test_alleen_je_eigen_agenda(client, admin):
    from tests.test_files import new_user

    headers, _ = admin
    [cal] = (await client.get(API, headers=headers)).json()["calendars"]
    eva = await new_user(client, headers, "eva@example.nl")
    r = await client.post(f"{API}/collections/{cal['id']}/feed", headers=eva)
    assert r.status_code == 404
    [book] = (await client.get(API, headers=headers)).json()["addressbooks"]
    r = await client.post(f"{API}/collections/{book['id']}/feed", headers=headers)
    assert r.status_code == 404
    assert (await client.get(f"{API}/collections/{cal['id']}/feed")).status_code == 401


def test_sleutel_niet_in_de_log():
    line = '"GET /ics/jonas/persoonlijk.ics?key=geheim123 HTTP/1.1" 200'
    assert "geheim123" not in _hide(line)
    assert logging.getLogger("uvicorn.access").filters
