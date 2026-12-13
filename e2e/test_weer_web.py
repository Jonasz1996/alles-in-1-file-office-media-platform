"""Weer in de browser (plugin weer): de pagina /weer en de tegel op Start uit de cache van de
server. De test zet de cache zelf klaar in de database (zoals de taak hem zou vullen), met de
server even uit: in CI heeft de server wel internet, en dan hield hij de echte data van Open-Meteo
nog 20 s in zijn geheugen (cache.MEM_S) na een eerdere test met de tegel op Start. De API-tests
staan in api/tests/test_weer.py."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from playwright.sync_api import expect

from conftest import Server

pytestmark = pytest.mark.p6
Z = ZoneInfo("Europe/Brussels")


def _cache(now: datetime) -> dict:
    at = datetime.now(UTC).isoformat()
    h0 = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=24)
    hours = [h0 + timedelta(hours=i) for i in range(72)]
    q0 = now.replace(minute=(now.minute // 15) * 15, second=0, microsecond=0)
    days = [now.date() + timedelta(days=i - 1) for i in range(15)]
    return {
        "lat": 50.8,
        "lon": 3.9,
        "name": "Schendelbeke",
        "attribution": "Weerdata: Open-Meteo.com (CC BY 4.0)",
        "kort": {
            "at": at,
            "data": {
                "current": {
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
                    "wind_gusts_10m": 41.0,
                    "uv_index": 0.3,
                },
                "hourly": [
                    {
                        "time": h.strftime("%Y-%m-%dT%H:%M"),
                        "temperature_2m": 3 + (h.hour % 12) / 2,
                        "apparent_temperature": 1.0,
                        "precipitation_probability": 40,
                        "precipitation": 0.4 if h.hour % 5 == 0 else 0,
                        "weather_code": 61 if h.hour % 5 == 0 else 3,
                        "wind_speed_10m": 15.0,
                        "wind_gusts_10m": 35.0,
                        "wind_direction_10m": 220,
                        "is_day": 1 if 8 <= h.hour < 17 else 0,
                        "visibility": 24000.0,
                        "uv_index": 0.2,
                    }
                    for h in hours
                ],
                "minutely": [
                    {
                        "time": (q0 + timedelta(minutes=15 * i)).strftime("%Y-%m-%dT%H:%M"),
                        "precipitation": 0.3 if 2 <= i < 4 else 0,
                    }
                    for i in range(12)
                ],
            },
        },
        "dagen": {
            "at": at,
            "data": {
                "daily": [
                    {
                        "time": d.isoformat(),
                        "weather_code": [61, 3, 0, 80][i % 4],
                        "temperature_2m_min": 1.0 + i % 3,
                        "temperature_2m_max": 7.0 + i % 4,
                        "precipitation_sum": 2.0,
                        "precipitation_probability_max": 70,
                        "wind_speed_10m_max": 20.0,
                        "wind_gusts_10m_max": 45.0,
                        "wind_direction_10m_dominant": 200,
                        "sunrise": f"{d.isoformat()}T08:35",
                        "sunset": f"{d.isoformat()}T16:38",
                        "uv_index_max": 0.8,
                        "sunshine_duration": 3600.0,
                    }
                    for i, d in enumerate(days)
                ]
            },
        },
        "lucht": {"at": at, "data": {"air": {"european_aqi": 27, "pm2_5": 8.1, "grass_pollen": 3}}},
    }


def _alarm() -> dict:
    now = datetime.now(UTC)
    return {
        "at": now.isoformat(),
        "data": {
            "items": [
                {
                    "id": "x",
                    "level": "yellow",
                    "kind": "wind",
                    "event": "Wind",
                    "headline": "Hevige windstoten mogelijk",
                    "onset": now.isoformat(),
                    "expires": (now + timedelta(hours=6)).isoformat(),
                    "areas": ["Oost-Vlaanderen"],
                }
            ]
        },
    }


def _seed(data_dir: Path) -> None:
    rows = {"weer:c:50.80,3.90": _cache(datetime.now(Z)), "weer:alarm": _alarm()}
    with contextlib.closing(sqlite3.connect(data_dir / "platform.db", timeout=10)) as db:
        for key, value in rows.items():
            db.execute(
                "INSERT OR REPLACE INTO setting (key, value, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), datetime.now(UTC).isoformat()),
            )
        db.commit()


def test_weer_pagina_en_tegel(browsers, server: Server, admin, user_factory) -> None:
    # Zonder ingestelde locatie is de standaard Brussel: eerst de locatie van de nepdata
    server.call(
        admin,
        "PUT",
        "/api/v1/admin/plugins/weer/options",
        json={"values": {"standaardlocatie": "Schendelbeke, 50.799, 3.899"}},
        expect=200,
    )
    # Vers (at = nu): de taak haalt na de herstart niets op, dus de echte bron overschrijft niets
    server.seeded(_seed)
    wim = user_factory(name="Wim Weer")
    page = browsers.context_as(wim).new_page()
    page.goto("/weer")
    expect(page.get_by_role("heading", name="Weer", exact=True)).to_be_visible()
    expect(page.locator(".weer-now-temp")).to_have_text("4°")
    expect(page.locator(".weer-rain")).to_contain_text("Droog tot")
    expect(page.locator(".weer-warning")).to_contain_text("Code geel")
    expect(page.locator(".weer-facts")).to_contain_text("19 km/h ZW")
    expect(page.locator(".weer-days tr")).to_have_count(14)
    if os.environ.get("WEER_SCREENSHOT"):
        page.screenshot(path=os.environ["WEER_SCREENSHOT"] + "-pagina.png", full_page=True)

    # Start: de tegel staat er standaard (nog niets aan Start veranderd)
    page.goto("/dashboard")
    tile = page.locator(".weer-tile")
    expect(tile).to_contain_text("Schendelbeke")
    expect(tile).to_have_class(re.compile("weer-tile-yellow"))
    tile.click()
    expect(page).to_have_url(re.compile(r"/weer$"))
