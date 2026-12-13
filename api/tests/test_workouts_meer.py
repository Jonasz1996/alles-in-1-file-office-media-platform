"""Workouts, tweede ronde (Jonas 13-12, wger uitzetten): spiergroepen, sjablonen, progressie,
supersets, kalender, statistieken, trofeeën, profiel, lichaamsmaten, voortgangsfoto's, export."""

from __future__ import annotations

import io
from datetime import date

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from PIL import Image

from app.db import get_engine
from app.main import app
from app.models import Base
from app.plugins import runtime
from app.routers import workouts_meer as M
from app.workouts import standard

pytestmark = pytest.mark.anyio
API = "/api/v1/workouts"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_standaard_spieren_en_sjablonen():
    names = {s[0] for s in standard.STANDARD}
    for _name, _en, _about, items in standard.TEMPLATES:
        assert {i[1] for i in items} <= names
    for name in names:
        prim, sec = standard.muscles_of(name)
        assert set(prim) | set(sec) <= set(standard.MUSCLES)


def test_reeksen():
    mon = date(2026, 12, 7)
    weeks = {date(2026, 11, 23), date(2026, 11, 30), mon}
    assert M.streaks(weeks, mon) == (3, 3)
    # deze week nog niet getraind: de reeks tot vorige week telt nog
    assert M.streaks({date(2026, 11, 30)}, mon) == (1, 1)
    assert M.streaks({date(2026, 11, 16)}, mon) == (0, 1)


async def test_migratie_gelijk_aan_het_model(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "workout" in repr(c)] == []


async def test_sjabloon_progressie_superset_kalender(client, admin, rt):
    headers, _ = admin
    ex = (await client.get(f"{API}/exercises", headers=headers)).json()
    bench = next(e for e in ex if e["name"] == "Bankdrukken")
    assert "borst" in bench["muscles"] and "triceps" in bench["muscles2"]

    t = (await client.get(f"{API}/templates", headers=headers)).json()
    assert len(t) == len(standard.TEMPLATES) and t[0]["days"]
    r = await client.post(f"{API}/templates/0", headers=headers)
    assert r.status_code == 201, r.text
    five = r.json()
    assert five["items"][0]["progression"]["mode"] == "linear"
    r = await client.post(f"{API}/templates/99", headers=headers)
    assert r.status_code == 404

    # Een eigen schema met superset, RIR, progressie, start en weekdagen
    r = await client.post(
        f"{API}/routines",
        json={
            "name": "Boven",
            "start": "2026-11-30",
            "schedule": {"A": [0, 3]},
            "items": [
                {
                    "day": "A",
                    "exercise_id": bench["id"],
                    "sets": 3,
                    "reps": "5",
                    "weight": 80,
                    "superset": "a",
                    "rir": 2,
                    "progression": {"mode": "linear", "weight_step": 2.5},
                },
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    rout = r.json()
    assert rout["schedule"] == {"A": [0, 3]} and rout["items"][0]["superset"] == "A"
    bad = await client.post(
        f"{API}/routines",
        json={"name": "x", "items": [], "schedule": {"A": [9]}},
        headers=headers,
    )
    assert bad.status_code == 201 and bad.json()["schedule"] == {}  # onbekende dagen vallen weg

    # Eerste training: 3x5 @80 gehaald → de volgende keer +2,5 kg
    r = await client.post(
        f"{API}/sessions",
        json={"routine_id": rout["id"], "day": "A", "started_at": "2026-12-01T05:30:00Z"},
        headers=headers,
    )
    s1 = r.json()
    assert s1["plan"][0]["superset"] == "A" and s1["plan"][0]["rir"] == 2
    body = {
        "name": "A",
        "day": "A",
        "started_at": "2026-12-01T05:30:00Z",
        "ended_at": "2026-12-01T06:30:00Z",
        "sets": [{"exercise_id": bench["id"], "reps": 5, "weight": 80, "rest_s": 120}] * 3,
    }
    r = await client.put(f"{API}/sessions/{s1['id']}", json=body, headers=headers)
    assert r.status_code == 200 and r.json()["sets"][0]["rest_s"] == 120
    assert r.json()["records"] == []  # de eerste keer is geen record
    r = await client.post(
        f"{API}/sessions",
        json={"routine_id": rout["id"], "day": "A", "started_at": "2026-12-03T18:00:00Z"},
        headers=headers,
    )
    s2 = r.json()
    assert [x["weight"] for x in s2["sets"]] == [82.5] * 3
    body2 = dict(body, started_at="2026-12-03T18:00:00Z", ended_at="2026-12-03T19:00:00Z")
    body2["sets"] = [{"exercise_id": bench["id"], "reps": 5, "weight": 82.5}] * 3
    r = await client.put(f"{API}/sessions/{s2['id']}", json=body2, headers=headers)
    kinds = {x["kind"] for x in r.json()["records"]}
    assert "best_weight" in kinds

    # Kopie en iCal
    r = await client.post(f"{API}/routines/{rout['id']}/copy", headers=headers)
    assert r.status_code == 201 and r.json()["name"] == "Boven (kopie)"
    assert r.json()["items"][0]["progression"]["mode"] == "linear"
    r = await client.get(f"{API}/routines/{rout['id']}/ical", headers=headers)
    assert r.status_code == 200 and "RRULE:FREQ=WEEKLY;BYDAY=MO,TH" in r.text
    assert "DTSTART;VALUE=DATE:20261130" in r.text

    # Kalender: twee trainingen en de geplande dagen
    cal = (await client.get(f"{API}/calendar?month=2026-12", headers=headers)).json()
    assert len(cal["days"]["2026-12-01"]["sessions"]) == 1
    assert cal["days"]["2026-12-03"]["planned"][0]["day"] == "A"
    assert "2026-12-02" not in cal["days"] or not cal["days"]["2026-12-02"]["planned"]
    r = await client.get(f"{API}/calendar?month=2026-13", headers=headers)
    assert r.status_code == 422

    # Statistieken en trofeeën
    st = (await client.get(f"{API}/stats?weeks=104", headers=headers)).json()
    assert st["total_sessions"] == 2 and st["muscles"]["borst"]["sets"] == 6
    assert st["muscles"]["triceps"]["sets"] == 3 and st["avg_minutes"] == 60
    tr = {x["id"]: x for x in (await client.get(f"{API}/trophies", headers=headers)).json()}
    assert tr["first"]["earned"] == "2026-12-01"
    assert tr["early"]["earned"] == "2026-12-01"  # 06:30 in Brussel
    assert tr["sessions-10"]["earned"] is None and tr["sessions-10"]["progress"] == 0.2

    # Export
    r = await client.get(f"{API}/export?what=sets", headers=headers)
    assert r.status_code == 200 and r.text.count("Bankdrukken") == 6
    r = await client.get(f"{API}/export", headers=headers)
    assert len(r.json()["sessions"]) == 2


async def test_profiel_maten_fotos(client, admin, rt):
    headers, _ = admin
    p = (await client.get(f"{API}/profile", headers=headers)).json()
    assert p["unit"] == "kg" and p["bar_kg"] == 20
    r = await client.put(
        f"{API}/profile",
        json={"unit": "lb", "height_cm": 182, "plates": [20, 20, 10, 0, 1.25]},
        headers=headers,
    )
    assert r.status_code == 200 and r.json()["plates"] == [20, 10, 1.25]
    assert (await client.get(f"{API}/profile", headers=headers)).json()["unit"] == "lb"
    r = await client.put(f"{API}/profile", json={"unit": "stone"}, headers=headers)
    assert r.status_code == 422

    r = await client.post(f"{API}/measures", json={"name": "Taille", "unit": "cm"}, headers=headers)
    assert r.status_code == 201
    cat = r.json()["id"]
    for day, v in (("2026-12-01", 84), ("2026-12-08", 83.5), ("2026-12-08", 83)):
        r = await client.put(
            f"{API}/measures/{cat}/values", json={"day": day, "value": v}, headers=headers
        )
        assert r.status_code == 200
    m = (await client.get(f"{API}/measures", headers=headers)).json()
    assert [x["value"] for x in m[0]["values"]] == [84, 83]
    r = await client.delete(f"{API}/measures/{cat}/values/2026-12-01", headers=headers)
    assert r.status_code == 204
    r = await client.get(f"{API}/export?what=measures", headers=headers)
    assert "Taille;cm;2026-12-08;83" in r.text

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "red").save(buf, "JPEG")
    r = await client.post(
        f"{API}/photos",
        files={"file": ("voor.jpg", buf.getvalue(), "image/jpeg")},
        data={"day": "2026-12-01", "note": "start"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    r = await client.post(
        f"{API}/photos",
        files={"file": ("x.txt", b"hallo", "text/plain")},
        data={"day": "2026-12-01"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_photo"
    ph = (await client.get(f"{API}/photos", headers=headers)).json()
    assert len(ph) == 1 and ph[0]["name"] == "voor.jpg" and ph[0]["note"] == "start"
    # Het bestand staat in Bestanden onder Sport/Voortgangsfoto's
    r = await client.patch(f"{API}/photos/{pid}", json={"note": "dag 1"}, headers=headers)
    assert r.json()["note"] == "dag 1"
    r = await client.delete(f"{API}/photos/{pid}", headers=headers)
    assert r.status_code == 204
    assert (await client.get(f"{API}/photos", headers=headers)).json() == []
    r = await client.delete(f"{API}/measures/{cat}", headers=headers)
    assert r.status_code == 204
