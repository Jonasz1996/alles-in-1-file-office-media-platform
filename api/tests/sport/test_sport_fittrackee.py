"""Sport → Overnemen uit FitTrackee, tegen een nagemaakte FitTrackee (httpx.MockTransport):
aanmelden met een cookie of een token, sporten, uitrusting, workouts met en zonder bestand,
een al geïmporteerd bestand aanvullen, foto's in Bestanden, nog eens overnemen zonder dubbels."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import anyio
import httpx
import pytest

from app.sport import fittrackee
from tests.sport.fitfile import activity
from tests.sport.test_sport_api import _import
from tests.sport.test_sport_core import gpx, line
from tests.test_shares import person

pytestmark = pytest.mark.anyio
API = "/api/v1/sport"
PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64

RUN = gpx(line(400), name="Origineel")
OLD = gpx(line(300, speed=4.0), name="Al eerder")


def _fit() -> bytes:
    start = datetime(2026, 11, 3, 7, 0, tzinfo=UTC)
    return activity(start, [(51.0 + i * 0.00003, 4.0, 10.0, i, None) for i in range(200)], sport=2)


def _workout(wid: str, sport_id: int, **kw):
    base = {
        "id": wid,
        "sport_id": sport_id,
        "title": "",
        "workout_date": "Sun, 01 Nov 2026 08:00:00 GMT",
        "duration": "0:20:00",
        "moving": "0:19:00",
        "distance": 5.0,
        "ascent": None,
        "descent": None,
        "ave_hr": None,
        "max_hr": None,
        "calories": None,
        "with_file": False,
        "original_file": None,
        "notes": None,
        "description": None,
        "equipments": [],
        "media_attachments": [],
        "weather_start": None,
        "weather_end": None,
    }
    return {**base, **kw}


WORKOUTS = [
    _workout(
        "w1",
        1,
        title="Ochtendloop",
        with_file=True,
        original_file="gpx",
        notes="Knie ok",
        description="Rustig",
        calories=310,
        equipments=[{"id": "e1"}],
        weather_start={"temperature": 7.5, "weather": "cloudy"},
        media_attachments=[{"id": "m1", "url": "https://ft.example.be/media/abc123.png"}],
    ),
    _workout(
        "w2",
        2,
        title="Woon-werk",
        workout_date="Mon, 02 Nov 2026 07:30:00 GMT",
        duration="1:30:00",
        moving="1:25:00",
        distance=40.0,
        ascent=120.0,
        ave_hr=131,
        max_speed=36.0,
        calories=900,
    ),
    _workout("w3", 2, title="FIT-rit", with_file=True, original_file="fit"),
    _workout("w4", 1, title="Zelfde als zip", with_file=True, original_file="gpx"),
    _workout("w5", 1, title="Kapot", duration=None),
]
FILES = {"w1": RUN, "w3": _fit(), "w4": OLD}


def fake(calls: list[str], *, cookie: bool = True) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path
        calls.append(path)
        if path == "/api/auth/login":
            body = json.loads(req.content)
            if body != {"email": "jonas@example.nl", "password": "geheim"}:
                return httpx.Response(401, json={"status": "error"})
            if cookie:
                return httpx.Response(
                    200,
                    json={"status": "success"},
                    headers={"set-cookie": "access_token_cookie=tok; HttpOnly; Secure; Path=/"},
                )
            return httpx.Response(200, json={"status": "success", "auth_token": "tok"})
        auth = req.headers.get("cookie") == "access_token_cookie=tok" or (
            req.headers.get("authorization") == "Bearer tok"
        )
        if not auth:
            return httpx.Response(401, json={"status": "error"})
        if path == "/api/config":
            return httpx.Response(200, json={"data": {"version": "1.4.0"}})
        if path == "/api/sports":
            sports = [{"id": 1, "label": "Running"}, {"id": 2, "label": "Cycling (Sport)"}]
            return httpx.Response(200, json={"data": {"sports": sports}})
        if path == "/api/equipments":
            eq = {
                "id": "e1",
                "label": "Pegasus",
                "equipment_type": {"label": "Shoes"},
                "description": "Blauw",
                "is_active": True,
                "default_for_sport_ids": [1],
            }
            return httpx.Response(200, json={"data": {"equipments": [eq]}})
        if path == "/api/workouts":
            page = int(req.url.params["page"])
            rows = WORKOUTS[:3] if page == 1 else WORKOUTS[3:]
            pag = {"has_next": page == 1, "total": len(WORKOUTS)}
            return httpx.Response(200, json={"data": {"workouts": rows}, "pagination": pag})
        if path.startswith("/api/workouts/"):
            parts = path.split("/")
            wid = parts[3]
            if len(parts) == 4:
                w = next((w for w in WORKOUTS if w["id"] == wid), None)
                if w is None:
                    return httpx.Response(404, json={})
                return httpx.Response(200, json={"data": {"workouts": [w]}})
            if path.endswith("/original/download") and wid in FILES:
                return httpx.Response(200, content=FILES[wid])
            return httpx.Response(404, json={})
        if path == "/media/abc123.png":
            return httpx.Response(200, content=PNG)
        return httpx.Response(404, json={})

    return httpx.MockTransport(handler)


async def _run(client, h):
    body = {"url": "https://ft.example.be/", "email": "jonas@example.nl", "password": "geheim"}
    r = await client.post(f"{API}/fittrackee", json=body, headers=h)
    assert r.status_code == 202, r.text
    for _ in range(500):
        r = await client.get(f"{API}/fittrackee", headers=h)
        if r.json()["state"] != "running":
            return r.json()
        await anyio.sleep(0.02)
    raise AssertionError("het overnemen eindigt niet")


async def _acts(client, h):
    r = await client.get(f"{API}/activities?limit=50", headers=h)
    return {a["name"]: a for a in r.json()["items"]}


async def test_overnemen_uit_fittrackee(client, admin, monkeypatch):
    jonas, _ = admin
    calls: list[str] = []
    monkeypatch.setattr(fittrackee, "transport", lambda: fake(calls))
    # Eerder al als bestand geïmporteerd: wordt aangevuld, niet dubbel
    [old] = await _import(client, jonas, "oud.gpx", OLD)

    st = await _run(client, jonas)
    assert st["state"] == "done", st
    assert (st["total"], st["done"], st["version"]) == (5, 5, "1.4.0")
    assert (st["new"], st["linked"], st["manual"], st["failed"]) == (2, 1, 1, 1), st
    assert st["gear"] == 1 and st["photos"] == 1
    assert "Kapot" in st["errors"][0]
    assert all("geheim" not in e for e in st["errors"])

    acts = await _acts(client, jonas)
    assert set(acts) == {"Ochtendloop", "Woon-werk", "FIT-rit", "Zelfde als zip"}
    assert acts["Zelfde als zip"]["id"] == old["id"]
    assert acts["FIT-rit"]["sport"] == "ride"

    r = await client.get(f"{API}/activities/{acts['Ochtendloop']['id']}", headers=jonas)
    run = r.json()
    assert run["sport"] == "run" and run["notes"] == "Rustig\n\nKnie ok"
    assert run["calories"] == 310 and [g["name"] for g in run["gear"]] == ["Pegasus"]
    assert run["meta"]["fittrackee"]["weather_start"]["temperature"] == 7.5
    [photo] = run["meta"]["photos"]
    r = await client.get(f"/api/v1/files/{photo}", headers=jonas)
    assert r.status_code == 200 and r.json()["name"] == "abc123.png"

    r = await client.get(f"{API}/activities/{acts['Woon-werk']['id']}", headers=jonas)
    ride = r.json()
    assert ride["sport"] == "ride" and ride["distance"] == pytest.approx(40000)
    assert ride["elapsed"] == 5400 and ride["moving"] == 5100 and ride["gain"] == 120
    assert ride["avg_hr"] == 131 and ride["calories"] == 900
    assert ride["max_speed"] == pytest.approx(10.0)

    gear = (await client.get(f"{API}/gear", headers=jonas)).json()
    assert [(g["name"], g["kind"], g["notes"], g["default_sports"]) for g in gear] == [
        ("Pegasus", "shoes", "Blauw", ["run"])
    ]
    assert gear[0]["count"] == 1

    # Wat je in Sport wijzigde blijft; nog eens overnemen maakt niets dubbel
    await client.patch(
        f"{API}/activities/{acts['Ochtendloop']['id']}", json={"name": "Mijn loop"}, headers=jonas
    )
    st = await _run(client, jonas)
    assert (st["new"], st["linked"], st["manual"], st["updated"]) == (0, 0, 0, 4), st
    assert st["gear"] == 0 and st["photos"] == 0
    acts = await _acts(client, jonas)
    assert len(acts) == 4 and "Mijn loop" in acts
    assert len((await client.get(f"{API}/gear", headers=jonas)).json()) == 1
    assert calls.count("/media/abc123.png") == 1


async def test_fittrackee_token_fouten_en_gasten(client, admin, monkeypatch):
    jonas, _ = admin
    calls: list[str] = []
    monkeypatch.setattr(fittrackee, "transport", lambda: fake(calls, cookie=False))
    st = await _run(client, jonas)
    assert st["state"] == "done" and st["new"] == 3, st

    # Fout wachtwoord: een vaste reden, nooit het wachtwoord
    r = await client.post(
        f"{API}/fittrackee",
        json={"url": "https://ft.example.be", "email": "jonas@example.nl", "password": "fout!"},
        headers=jonas,
    )
    assert r.status_code == 202
    for _ in range(200):
        st = (await client.get(f"{API}/fittrackee", headers=jonas)).json()
        if st["state"] != "running":
            break
        await anyio.sleep(0.02)
    assert st["state"] == "failed" and "weigert" in st["message"]
    assert "fout!" not in json.dumps(st)

    r = await client.post(
        f"{API}/fittrackee",
        json={"url": "ftp://ft.example.be", "email": "a@b.c", "password": "x"},
        headers=jonas,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sport_ft_url"

    anna, _ = await person(client, jonas, "anna@example.nl")
    assert (await client.get(f"{API}/fittrackee", headers=anna)).json() is None


def test_omzetten():
    assert fittrackee.parse_span("1 day, 2:00:01") == 93601
    assert fittrackee.parse_span("0:45:00.500000") == 2700.5
    assert fittrackee.parse_span("") is None
    when = fittrackee.parse_when("Mon, 01 Jan 2018 07:00:00 GMT")
    assert when == datetime(2018, 1, 1, 7, tzinfo=UTC)
    assert fittrackee.sport_of("Mountain Biking") == "mtb"
    assert fittrackee.sport_of("Walking") == "walk"
    assert fittrackee.gear_kind("Bike Trainer") == "trainer"
    assert fittrackee.check_base("https://ft.example.be/api/") == "https://ft.example.be"
    with pytest.raises(fittrackee.FtError):
        fittrackee.check_base("javascript:alert(1)")
