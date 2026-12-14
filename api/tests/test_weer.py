"""Plugin weer (app/weer, routers/weer.py): weercodes, eenheden, ontbrekende velden, cache-verval,
waarschuwingen per provincie, meldingen met probleem-ID, en de API met een nep-Open-Meteo."""

from __future__ import annotations

import io
from datetime import UTC, datetime, timedelta

import pytest

from app import ntfy_media
from app.main import app
from app.plugins import catalog, runtime
from app.weer import bron as B
from app.weer import cache, codes, dienst, radar, regels

pytestmark = pytest.mark.anyio
API = "/api/v1/weer"
Z = regels.ZONE


def test_manifest():
    p = catalog.by_id()["weer"]
    assert p.builtin and p.default_on and p.migrations == ()
    assert p.routers == ("app.routers.weer:router",) and p.tasks == ("app.weer.dienst:loop",)
    assert p.menu == "thuis"


def test_weercodes():
    assert codes.describe(0) == ("heldere lucht", "zon")
    assert codes.describe(0, 0) == ("heldere lucht", "maan")
    assert codes.describe(2, 0) == ("gedeeltelijk bewolkt", "maan-wolk")
    assert codes.describe(63) == ("regen", "regen")
    assert codes.describe(99) == ("onweer met zware hagel", "onweer")
    # Ontbrekend of onbekend: geen fout
    assert codes.describe(None) == ("onbekend", "wolk")
    assert codes.describe(42) == ("onbekend", "wolk")
    assert codes.describe("x") == ("onbekend", "wolk")


def test_wind_en_eenheden():
    assert codes.wind_dir(218) == "ZW"
    assert codes.wind_dir(0) == "N" and codes.wind_dir(359) == "N" and codes.wind_dir(90) == "O"
    assert codes.wind_dir(None) == ""
    assert codes.beaufort(0.5) == 0 and codes.beaufort(30) == 5 and codes.beaufort(120) == 12
    # Open-Meteo krijgt altijd km/h (de oude app toonde m/s met label km/h)
    p = B.OpenMeteo()._base(50.799, 3.899)
    assert p["wind_speed_unit"] == "kmh" and p["timezone"] == "Europe/Brussels"
    assert p["latitude"] == "50.80" and p["longitude"] == "3.90"


def test_maan_en_graaddagen():
    m = codes.moon(datetime(2000, 1, 6, 18, 14, tzinfo=UTC))
    assert m["name"] == "nieuwe maan" and m["lit"] == 0
    assert codes.moon(datetime(2000, 1, 21, 12, tzinfo=UTC))["name"] == "volle maan"
    assert codes.degree_days(2, 8) == 11.5 and codes.degree_days(15, 25) == 0
    assert codes.degree_days(None, 5) is None


def test_ontbrekende_velden():
    rows = B._rows({"time": ["a", "b"], "x": [1]}, ("x", "y"))
    assert rows == [{"time": "a", "x": 1, "y": None}, {"time": "b", "x": None, "y": None}]
    assert B._rows(None, ("x",)) == []


def test_provincies():
    assert B.province_of(50.799, 3.899) == "Oost-Vlaanderen"  # Schendelbeke
    assert B.province_of(51.21, 4.40) == "Antwerpen"
    assert B.province_named("Provincie Oost-Vlaanderen") == "Oost-Vlaanderen"
    assert B.province_named("Flandre-Orientale") == "Oost-Vlaanderen"
    assert B.province_named("Brabant wallon") == "Waals-Brabant"
    assert B.province_named("Vlaams-Brabant") == "Vlaams-Brabant"
    assert B.province_named("Liège") == "Luik"


def feed(
    level="3; orange; Severe", area="Oost-Vlaanderen", kind="1; Wind", expires=None, cancel=False
):
    expires = expires or (datetime.now(UTC) + timedelta(hours=6)).isoformat()
    return {
        "warnings": [
            {
                "uuid": "u1",
                "alert": {
                    "identifier": "id1",
                    "msgType": "Cancel" if cancel else "Alert",
                    "info": [
                        {
                            "language": "fr-BE",
                            "event": "Vent",
                            "parameter": [
                                {"valueName": "awareness_level", "value": level},
                                {"valueName": "awareness_type", "value": kind},
                            ],
                            "area": [{"areaDesc": "Flandre-Orientale"}],
                        },
                        {
                            "language": "nl-BE",
                            "event": "Wind",
                            "headline": "Zware windstoten",
                            "onset": datetime.now(UTC).isoformat(),
                            "expires": expires,
                            "parameter": [
                                {"valueName": "awareness_level", "value": level},
                                {"valueName": "awareness_type", "value": kind},
                            ],
                            "area": [{"areaDesc": area}],
                        },
                    ],
                },
            }
        ]
    }


def test_meteoalarm_filter_per_provincie():
    items = B.parse_meteoalarm(feed())
    assert len(items) == 1 and items[0]["level"] == "orange" and items[0]["kind"] == "wind"
    assert items[0]["event"] == "Wind"  # het Nederlandse blok
    assert B.for_province(items, "Oost-Vlaanderen") == items
    assert B.for_province(items, "Limburg") == []
    assert B.parse_meteoalarm(feed(cancel=True)) == []
    assert B.parse_meteoalarm(feed(level="1; green; Minor")) == []
    assert B.parse_meteoalarm(None) == [] and B.parse_meteoalarm({"warnings": [None]}) == []
    # Voorbij: niet meer actief
    old = feed(expires=(datetime.now(UTC) - timedelta(hours=1)).isoformat())
    alarm = {"data": {"items": B.parse_meteoalarm(old)}, "at": cache.now().isoformat()}
    assert regels.active_warnings(alarm, "Oost-Vlaanderen") == []


def test_cache_verval():
    now = cache.now()
    assert cache.due(None, "kort")
    assert not cache.due({"at": (now - timedelta(minutes=5)).isoformat()}, "kort", now)
    assert cache.due({"at": (now - timedelta(minutes=16)).isoformat()}, "kort", now)
    assert not cache.due({"at": (now - timedelta(minutes=30)).isoformat()}, "dagen", now)
    # Na een mislukte poging ook wachten
    block = {"at": (now - timedelta(hours=3)).isoformat(), "tried": now.isoformat()}
    assert not cache.due(block, "kort", now)
    assert cache.fresh(block, now)
    assert not cache.fresh({"at": (now - timedelta(hours=25)).isoformat()}, now)
    assert cache.loc_key(50.799, 3.899) == "50.80,3.90"


def test_regen_binnen_het_uur():
    now = datetime(2026, 12, 8, 14, 5, tzinfo=Z)

    def rows(*mm):
        start = datetime(2026, 12, 8, 14, 0)
        return [
            {
                "time": (start + timedelta(minutes=15 * i)).isoformat(timespec="minutes"),
                "precipitation": v,
            }
            for i, v in enumerate(mm)
        ]

    assert regels.rain_sentence(rows(0, 0, 0.2, 0.3), now) == "Droog tot 14:30, daarna lichte regen"
    assert regels.rain_sentence(rows(0.3, 0.4, 0, 0), now) == "Lichte regen tot 14:30, daarna droog"
    assert regels.rain_sentence(rows(*[0] * 12), now) == "Droog de komende 3 uur"
    assert regels.rain_sentence(rows(3, 3, 3, 3), now) == "Zware regen de komende 1 uur"
    assert regels.rain_sentence([], now) == ""
    assert regels.rain_sentence(rows(0, None, 0), now).startswith("Droog")


def openmeteo(now: datetime, *, gusts=True, tmin=-3.0) -> dict[str, dict]:
    """Nep-antwoorden van Open-Meteo rond `now` (Brusselse tijd)."""
    h0 = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=24)
    hours = [h0 + timedelta(hours=i) for i in range(72)]
    hourly = {
        "time": [h.strftime("%Y-%m-%dT%H:%M") for h in hours],
        "temperature_2m": [tmin if 2 <= h.hour <= 6 else 5.0 for h in hours],
        "precipitation": [0.0] * 72,
        "precipitation_probability": [10] * 72,
        "weather_code": [3] * 72,
        "wind_speed_10m": [12.0] * 72,
        "is_day": [1 if 8 <= h.hour < 17 else 0 for h in hours],
        "visibility": [24000.0] * 72,
    }
    if gusts:
        hourly["wind_gusts_10m"] = [30.0] * 72
    q0 = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    current = {
        "time": q0.strftime("%Y-%m-%dT%H:%M"),
        "temperature_2m": 4.2,
        "apparent_temperature": 0.9,
        "relative_humidity_2m": 88,
        "is_day": 1,
        "weather_code": 61,
        "cloud_cover": 100,
        "pressure_msl": 1012.3,
        "wind_speed_10m": 19.4,
        "wind_direction_10m": 218,
    }
    if gusts:
        current["wind_gusts_10m"] = 41.0
    days = [now.date() + timedelta(days=i - 1) for i in range(15)]
    return {
        "kort": {
            "current": current,
            "hourly": hourly,
            "minutely_15": {
                "time": [
                    (q0 + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M") for i in range(12)
                ],
                "precipitation": [0, 0, 0.3, 0.3] + [0] * 8,
            },
        },
        "dagen": {
            "daily": {
                "time": [d.isoformat() for d in days],
                "weather_code": [61] * 15,
                "temperature_2m_min": [1.0] * 15,
                "temperature_2m_max": [7.0] * 15,
                "precipitation_sum": [2.0] * 15,
                "precipitation_probability_max": [70] * 15,
                "wind_speed_10m_max": [20.0] * 15,
                "wind_gusts_10m_max": [45.0] * 15,
                "wind_direction_10m_dominant": [200] * 15,
                "sunrise": [f"{d.isoformat()}T08:35" for d in days],
                "sunset": [f"{d.isoformat()}T16:38" for d in days],
                "uv_index_max": [0.8] * 15,
                "sunshine_duration": [3600.0] * 15,
            }
        },
        "lucht": {"current": {"time": "x", "european_aqi": 27, "pm2_5": 8.1, "birch_pollen": None}},
    }


@pytest.fixture
def nep(monkeypatch):
    calls: list[str] = []
    state = {"now": regels.local_now(), "gusts": True, "alarm": feed()}

    async def fetch_json(url, params=None):
        calls.append(url)
        data = openmeteo(state["now"], gusts=state["gusts"])
        if url == B.FORECAST and "current" in (params or {}):
            return data["kort"]
        if url == B.FORECAST:
            return data["dagen"]
        if url == B.AIR:
            return data["lucht"]
        if url == B.GEOCODING:
            return {
                "results": [
                    {
                        "name": "Schendelbeke",
                        "latitude": 50.799,
                        "longitude": 3.899,
                        "country_code": "BE",
                        "admin1": "Vlaanderen",
                        "admin2": "Provincie Oost-Vlaanderen",
                    }
                ]
            }
        if url == B.METEOALARM:
            return state["alarm"]
        if url == B.RAINVIEWER:
            return {
                "host": "https://tilecache.rainviewer.com",
                "radar": {"past": [{"time": 1765190400, "path": "/v2/radar/abc"}]},
            }
        raise B.BronFout("onbekend")

    async def fetch_bytes(url):
        from PIL import Image

        calls.append(url)
        out = io.BytesIO()
        Image.new("RGBA", (256, 256), (0, 0, 255, 128)).save(out, "PNG")
        return out.getvalue()

    monkeypatch.setattr(B, "fetch_json", fetch_json)
    monkeypatch.setattr(B, "fetch_bytes", fetch_bytes)
    cache.forget_memory()
    ntfy_media._sent.clear()
    yield calls, state
    cache.forget_memory()


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_eigen_drempels():
    now = datetime(2026, 12, 8, 20, 0, tzinfo=Z)
    data = openmeteo(now)
    entry = {
        "kort": {
            "data": {"hourly": B._rows(data["kort"]["hourly"], B.HOURLY)},
            "at": cache.now().isoformat(),
        }
    }
    found = regels.thresholds(entry, regels.merge_drempels({}), now)
    assert [f["soort"] for f in found] == ["vorst"]
    assert found[0]["datum"] == "2026-12-09" and found[0]["value"] == -3.0
    assert regels.thresholds(entry, regels.merge_drempels({"vorst": False}), now) == []
    assert [
        f["soort"] for f in regels.thresholds(entry, regels.merge_drempels({"wind_grens": 20}), now)
    ] == ["vorst", "storm"]
    assert regels.merge_drempels({"wind_grens": "abc", "vorst": "ja"})["wind_grens"] == 75.0


async def test_api_cache_en_pagina(client, admin, rt, nep):
    calls, _state = nep
    headers, _ = admin
    # Pagina openen zonder cache: geen aanroep naar een bron, wel een antwoord
    r = await client.get(f"{API}/huidig", headers=headers)
    assert r.status_code == 200 and r.json()["available"] is False and calls == []
    # Zonder standaardlocatie in Beheer: Brussel (publieke release, 13/12)
    assert r.json()["location"]["name"] == "Brussel"
    assert r.json()["location"]["province"] == "Brussel"

    # Zoeken (Geocoding, nl) en met een klik ophalen
    r = await client.get(f"{API}/zoek", params={"q": "Schendelbeke"}, headers=headers)
    assert r.status_code == 200 and r.json()[0]["province"] == "Oost-Vlaanderen"
    r = await client.get(f"{API}/voorspelling", params={"ophalen": 1}, headers=headers)
    body = r.json()
    assert r.status_code == 200 and body["available"], body
    assert body["current"]["wind"] == 19.4 and body["current"]["wind_dir"] == "ZW"
    assert body["current"]["gusts"] == 41.0 and body["current"]["visibility_km"] == 24.0
    assert body["text"] == "lichte regen" and body["rain"].startswith("Droog tot")
    assert len(body["hourly"]) == 48 and len(body["daily"]) == 14
    assert body["air"]["european_aqi"] == 27 and body["air_text"] == "redelijk"
    assert body["attribution"] == "Weerdata: Open-Meteo.com (CC BY 4.0)"
    n = len(calls)

    # Tweetaligheid (webcheck 14/12 ronde 2): met Accept-Language en alles in het Engels
    en = {**headers, "Accept-Language": "en"}
    body = (await client.get(f"{API}/voorspelling", headers=en)).json()
    assert body["current"]["wind_dir"] == "SW" and body["text"] == "light rain"
    assert body["rain"].startswith("Dry until") and body["air_text"] == "fair"
    assert body["current"]["feels_text"].startswith("Feels")
    assert all(d["text"] and d["text"] in codes.CODES_EN.values() for d in body["daily"])
    assert body["moon"]["name"] in codes.FASES_EN.values()
    # en zonder taal weer Nederlands
    body = (await client.get(f"{API}/voorspelling", headers=headers)).json()
    assert body["text"] == "lichte regen" and body["current"]["wind_dir"] == "ZW"

    # Nog eens: alles uit de cache, geen nieuwe aanroep
    r = await client.get(f"{API}/voorspelling", headers=headers)
    assert r.json()["available"] and len(calls) == n
    r = await client.get(f"{API}/huidig", headers=headers)
    assert r.json()["temp"] == 4.2 and r.json()["min"] == 1.0 and len(calls) == n

    # Health zonder login
    r = await client.get(f"{API}/gezondheid")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert "open-meteo:kort" in r.json()["sources"]


async def test_windstoten_ontbreken(client, admin, rt, nep):
    _calls, state = nep
    state["gusts"] = False
    headers, _ = admin
    r = await client.get(f"{API}/voorspelling", params={"ophalen": 1}, headers=headers)
    assert r.status_code == 200 and r.json()["current"]["gusts"] is None


async def test_bron_plat_laatste_goede_data(client, admin, rt, nep, settings, monkeypatch):
    headers, _ = admin
    await client.get(f"{API}/voorspelling", params={"ophalen": 1}, headers=headers)

    async def plat(url, params=None):
        raise B.BronFout("HTTP 503")

    monkeypatch.setattr(B, "fetch_json", plat)
    r = await client.post(f"{API}/vernieuwen", headers=headers)
    assert r.status_code == 200
    assert r.json()["sources"]["open-meteo:kort"]["error"] == "HTTP 503"
    cache.forget_memory()
    r = await client.get(f"{API}/huidig", headers=headers)
    assert r.json()["available"] and r.json()["temp"] == 4.2  # de laatste goede data


async def test_voorkeuren(client, admin, rt, nep):
    headers, _ = admin
    body = {
        "default": {"name": "Gent", "lat": 51.05, "lon": 3.72},
        "favorites": [
            {"name": "Ninove", "lat": 50.83, "lon": 4.02},
            {"name": "x", "lat": 999, "lon": 0},
        ],
        "drempels": {"wind_grens": 90},
        "ochtend": True,
    }
    r = await client.put(f"{API}/voorkeuren", json=body, headers=headers)
    p = r.json()
    assert r.status_code == 200 and p["default"]["province"] == "Oost-Vlaanderen"
    assert [f["name"] for f in p["favorites"]] == ["Ninove"]
    assert p["drempels"]["wind_grens"] == 90 and p["ochtend"] is True
    r = await client.get(f"{API}/voorkeuren", headers=headers)
    assert r.json()["default"]["name"] == "Gent" and "Luik" in r.json()["provinces"]


async def test_radar(client, admin, rt, nep, settings):
    calls, _ = nep
    headers, _ = admin
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db import get_engine

    async with AsyncSession(get_engine(settings)) as s:
        await dienst.refresh_radar(s, force=True)
    r = await client.get(f"{API}/radar", headers=headers)
    assert r.status_code == 200 and r.json()["frames"] == [{"time": 1765190400}]
    r = await client.get(
        f"{API}/radar/1765190400.png", params={"lat": 50.8, "lon": 3.9}, headers=headers
    )
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert all("/256/7/" in u and "/2/1_0.png" in u for u in calls if "tilecache" in u)
    n = len(calls)
    r = await client.get(
        f"{API}/radar/1765190400.png", params={"lat": 50.8, "lon": 3.9}, headers=headers
    )
    assert len(calls) == n  # uit het geheugen
    r = await client.get(f"{API}/radar/1.png", params={"lat": 50.8, "lon": 3.9}, headers=headers)
    assert r.status_code == 404


def test_radar_venster():
    tiles, _, (ox, oy) = radar.tiles_for(50.8, 3.9)
    assert len(tiles) in (4, 6, 9) and 0 <= ox < radar.TILE and 0 <= oy < radar.TILE
    cx, cy = radar.world_px(0, 0)
    assert cx == cy == radar.TILE * 64


async def test_meldingen_probleem_id(client, admin, rt, nep, settings, monkeypatch):
    """Oranje waarschuwing → melding met vaste ID; rood → update; weg → opgelost."""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db import get_engine
    from app.models import Notification

    _calls, state = nep
    sent: list[ntfy_media.Message] = []

    async def post(cfg, msg):
        sent.append(msg)
        return True, "ok"

    monkeypatch.setattr(ntfy_media, "post", post)
    from app import plugins

    await_store = plugins.store
    async with AsyncSession(get_engine(settings)) as s:
        await await_store(s, "ntfy-media", options={"url": "http://ntfy", "token": "t"})
        # Een plek in Oost-Vlaanderen (de waarschuwing van de nep-MeteoAlarm)
        await await_store(s, "weer", options={"standaardlocatie": "Schendelbeke, 50.799, 3.899"})
        await plugins.read(s, fresh=True)
    eng = get_engine(settings)

    async def ronde():
        async with AsyncSession(eng, expire_on_commit=False) as s:
            await dienst.run_round(settings, s)
        from app import notify

        await notify.drain()

    await ronde()
    async with AsyncSession(eng) as s:
        rows = (
            (await s.execute(select(Notification).where(Notification.kind == "weer")))
            .scalars()
            .all()
        )
    opened = [r for r in rows if r.params["state"] == "open"]
    ids = {r.params["id"] for r in opened}
    today = regels.local_now().date().isoformat()
    assert f"weer:schendelbeke:wind:{today}" in ids
    wind = next(r for r in opened if r.params["kind"] == "wind")
    assert wind.params["prio"] == 4 and wind.link == "/weer"
    # Ook in het Engels (webcheck 14/12 ronde 2), voor notify_text en de web-app
    assert wind.params["title"].startswith("Code oranje voor wind in")
    assert wind.params["title_en"].startswith("Code orange for wind in")
    from app.notify_text import text as notify_text

    assert notify_text("weer", wind.params, "en")[1].startswith("Code orange for wind in")
    assert notify_text("weer", wind.params, "nl")[1].startswith("Code oranje voor wind in")
    assert any(m.key == f"weer:schendelbeke:wind:{today}" and m.priority == 4 for m in sent)

    # Nog een ronde: niets nieuws
    n = len(sent)
    await ronde()
    assert len(sent) == n

    # Rood: update met dezelfde ID (binnen het uur toch gestuurd)
    state["alarm"] = feed(level="4; red; Extreme")
    async with AsyncSession(eng) as s:
        await dienst.refresh_alarm(s, force=True)
    await ronde()
    assert any(m.key == f"weer:schendelbeke:wind:{today}" and m.priority == 5 for m in sent[n:])

    # Voorbij: opgelost (prioriteit 1, tag opgelost)
    state["alarm"] = {"warnings": []}
    async with AsyncSession(eng) as s:
        await dienst.refresh_alarm(s, force=True)
        st = await cache.get(s, dienst.STATE_KEY, mem=False)
        pid = f"weer:schendelbeke:wind:{today}"
        st[pid]["until"] = (cache.now() - timedelta(minutes=1)).isoformat()
        await cache.put(s, dienst.STATE_KEY, st)
    m = len(sent)
    await ronde()
    done = [x for x in sent[m:] if x.key == pid]
    assert done and done[0].priority == 1 and "opgelost" in done[0].tags
    assert ntfy_media.sequence_id(pid) == f"media-weer-schendelbeke-wind-{today}"


async def test_uit_geen_routes(client, admin, settings):
    headers, _ = admin
    r = await client.get(f"{API}/huidig", headers=headers)
    assert r.status_code == 404


async def test_thuis_adviezen(client, admin, rt, nep, settings):
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db import get_engine
    from app.models import HomeItem, HomeReminder, User
    from app.weer import thuis

    headers, _ = admin
    now = datetime.now(Z).replace(hour=20, minute=0, second=0, microsecond=0)
    data = openmeteo(now)
    entry = {
        "kort": {
            "data": {"hourly": B._rows(data["kort"]["hourly"], B.HOURLY)},
            "at": cache.now().isoformat(),
        },
        "dagen": {
            "data": {
                "daily": [
                    {
                        **d,
                        "precipitation_sum": 0,
                        "precipitation_probability_max": 0,
                        "wind_gusts_10m_max": 30,
                    }
                    for d in B._rows(data["dagen"]["daily"], B.DAILY)
                ]
            },
            "at": cache.now().isoformat(),
        },
    }
    async with AsyncSession(get_engine(settings)) as s:
        uid = (await s.execute(select(User.id))).scalars().first()
        s.add(HomeItem(user_id=uid, kind="plant", title="Olijf", data={"locatie": "Terras"}))
        s.add(HomeItem(user_id=uid, kind="plant", title="Ficus", data={"locatie": "Living"}))
        s.add(HomeItem(user_id=uid, kind="vehicle", title="Auto", data={}))
        s.add(
            HomeReminder(
                user_id=uid,
                plugin="thuis-onderhoud",
                key="taak",
                title="Dakgoot reinigen",
                due=now.date(),
            )
        )
        await s.commit()
        tips = await thuis.advice(s, uid, entry, regels.merge_drempels({}), now)
    soorten = {t["soort"]: t["text"] for t in tips}
    assert "1 buitenplant binnen" in soorten["planten-vorst"]
    assert soorten["ruiten"].startswith("Ruiten krabben morgenochtend")
    assert "Dakgoot reinigen" in soorten["buitenwerk"]
    r = await client.get(f"{API}/thuis", headers=headers)
    assert r.status_code == 200 and "advice" in r.json()
