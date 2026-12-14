"""Workouts (plugin workouts, routers/workouts.py, app/workouts): oefeningen, schema's,
trainingen, voortgang, lichaamsgewicht, overnemen uit wger (met een nep-wger); uit = 404."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx
import pytest

from app.main import app
from app.plugins import catalog, runtime
from app.routers import workouts as R
from app.workouts import standard, stats, wger
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/workouts"


def test_manifest():
    p = catalog.by_id()["workouts"]
    assert p.builtin and p.default_on and p.migrations == ("0058", "0063")
    assert p.routers == ("app.routers.workouts:router", "app.routers.workouts_meer:router")


def test_e1rm_en_samenvatting():
    assert stats.e1rm(100, 1) == 100
    assert stats.e1rm(100, 5) == pytest.approx(116.67)
    assert stats.e1rm(100, 15) is None and stats.e1rm(None, 5) is None
    p = stats.summarize([stats.SetRow(10, 60, None, None), stats.SetRow(8, 70, None, None)])
    assert p.best_weight == 70 and p.volume == 1160 and p.max_reps == 10 and p.sets == 2


def test_standaard_vaste_ids():
    names = [s[0] for s in standard.STANDARD]
    assert len(names) == len(set(names))
    assert standard.standard_id("Bankdrukken") == standard.standard_id("Bankdrukken")
    assert {s[2] for s in standard.STANDARD} <= set(standard.CATEGORIES)
    assert {s[3] for s in standard.STANDARD} <= set(standard.EQUIPMENT)


def test_gewicht_csv():
    rows, skipped = R.parse_weight_csv(
        "Date,Weight\n2024-01-02,80.5\n03/01/2024;x\n04-01-2024,79\n"
    )
    assert rows == [(R.date(2024, 1, 2), 80.5), (R.date(2024, 1, 4), 79.0)]
    assert skipped == 1  # de kopregel (een regel met één kolom telt niet)
    rows, _ = R.parse_weight_csv("datum;gewicht\n05-01-2024;78,4\n")
    assert rows == [(R.date(2024, 1, 5), 78.4)]


def test_wger_eenheden():
    assert wger.kg(100, 2, False) == pytest.approx(45.36)
    assert wger.kg(50, 1, False) == 50 and wger.kg(50, 3, False) is None
    assert wger.reps_of(10, 1) == (10, None, None)
    assert wger.reps_of(30, 3) == (None, 30, None)
    assert wger.reps_of(2, 6) == (None, None, 2000)
    assert wger.first_value([{"iteration": 2, "value": "9"}, {"iteration": 1, "value": "8"}]) == 8
    assert wger.check_base("https://wger.example.be/api/v2/") == "https://wger.example.be"
    with pytest.raises(wger.WgerError):
        wger.check_base("ftp://x")


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_schema_training_voortgang(client, admin, rt):
    headers, _ = admin
    ex = (await client.get(f"{API}/exercises", headers=headers)).json()
    assert len(ex) == len(standard.STANDARD)
    bench = next(e for e in ex if e["name"] == "Bankdrukken")
    assert bench["own"] is False
    # Een standaardoefening kan niemand wijzigen
    r = await client.patch(f"{API}/exercises/{bench['id']}", json={"name": "x"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_standard"
    r = await client.post(
        f"{API}/exercises", json={"name": "Sled push", "category": "benen"}, headers=headers
    )
    assert r.status_code == 201 and r.json()["own"]
    sled = r.json()["id"]

    r = await client.post(
        f"{API}/routines",
        json={
            "name": "Push/Pull",
            "items": [
                {"day": "Push", "exercise_id": bench["id"], "sets": 3, "reps": "5", "weight": 80},
                {"day": "Pull", "exercise_id": sled, "sets": 2, "reps": "10-12"},
            ],
        },
        headers=headers,
    )
    assert r.status_code == 201, r.text
    routine = r.json()
    assert routine["days"] == ["Push", "Pull"] and len(routine["items"]) == 2

    # Starten met dag Push: 3 sets bankdrukken van 5 x 80, nog niet gedaan
    r = await client.post(
        f"{API}/sessions",
        json={"routine_id": routine["id"], "day": "Push", "started_at": "2026-12-01T18:00:00Z"},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    s1 = r.json()
    assert [(x["reps"], x["weight"], x["done"]) for x in s1["sets"]] == [(5, 80, False)] * 3
    body = {
        "name": "Push",
        "day": "Push",
        "started_at": "2026-12-01T18:00:00Z",
        "ended_at": "2026-12-01T19:00:00Z",
        "impression": 3,
        "sets": [
            {"exercise_id": bench["id"], "reps": 5, "weight": 80},
            {"exercise_id": bench["id"], "reps": 5, "weight": 85},
            {"exercise_id": bench["id"], "reps": 3, "weight": 90, "done": False},
        ],
    }
    r = await client.put(f"{API}/sessions/{s1['id']}", json=body, headers=headers)
    assert r.status_code == 200 and r.json()["impression"] == 3

    # Tweede keer: zonder gewicht in het schema neemt hij dat van vorige keer; hier staat het
    # gewicht in het schema; "previous" toont wat je deed
    r = await client.post(
        f"{API}/sessions",
        json={"routine_id": routine["id"], "day": "Push", "started_at": "2026-12-04T18:00:00Z"},
        headers=headers,
    )
    s2 = r.json()
    assert [(x["reps"], x["weight"]) for x in s2["previous"][bench["id"]]] == [(5, 80), (5, 85)]
    body2 = dict(body, started_at="2026-12-04T18:00:00Z", ended_at=None)
    body2["sets"] = [{"exercise_id": bench["id"], "reps": 3, "weight": 95}]
    await client.put(f"{API}/sessions/{s2['id']}", json=body2, headers=headers)

    last = await client.get(f"{API}/exercises/{bench['id']}/last", headers=headers)
    assert [(x["reps"], x["weight"]) for x in last.json()] == [(3, 95)]
    p = (await client.get(f"{API}/exercises/{bench['id']}/progress", headers=headers)).json()
    assert [x["best_weight"] for x in p["points"]] == [85, 95]
    assert p["records"]["best_weight"]["value"] == 95
    assert p["records"]["volume"]["value"] == 825  # 5x80 + 5x85
    lst = (await client.get(f"{API}/sessions?limit=1", headers=headers)).json()
    assert lst["items"][0]["id"] == s2["id"] and lst["cursor"]
    nxt = await client.get(f"{API}/sessions", params={"before": lst["cursor"]}, headers=headers)
    assert [x["id"] for x in nxt.json()["items"]] == [s1["id"]]
    assert nxt.json()["items"][0]["volume"] == 825 and nxt.json()["items"][0]["sets"] == 2

    # Een eigen oefening in gebruik kan niet weg; een vreemde oefening in een set ook niet
    assert (await client.delete(f"{API}/exercises/{sled}", headers=headers)).status_code == 409
    bad = dict(body, sets=[{"exercise_id": routine["id"], "reps": 1}])
    r = await client.put(f"{API}/sessions/{s1['id']}", json=bad, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_exercise"
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["total_sessions"] == 2 and ov["routines"] == 1 and len(ov["weeks"]) == 12


async def test_alleen_van_jezelf(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post(f"{API}/sessions", json={}, headers=headers)
    sid = r.json()["id"]
    async with maker(settings)() as session:
        await create_user(session, "ines@example.com", display_name="Ines")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "ines@example.com", "password": PASSWORD}
    )
    ines = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(f"{API}/sessions/{sid}", headers=ines)).status_code == 404
    assert (await client.get(f"{API}/sessions", headers=ines)).json()["items"] == []


async def test_gewicht(client, admin, rt):
    headers, _ = admin
    r = await client.put(
        f"{API}/weight", json={"day": "2026-12-01", "weight": 82.3}, headers=headers
    )
    assert r.json() == {"day": "2026-12-01", "weight": 82.3, "note": ""}
    await client.put(f"{API}/weight", json={"day": "2026-12-01", "weight": 82.0}, headers=headers)
    r = await client.post(
        f"{API}/weight/import", json={"text": "2026-12-01,81.5\n2026-12-02,81"}, headers=headers
    )
    assert r.json() == {"added": 1, "updated": 1, "skipped": 0}
    w = (await client.get(f"{API}/weight", headers=headers)).json()
    assert [(x["day"], x["weight"]) for x in w] == [("2026-12-01", 81.5), ("2026-12-02", 81)]
    assert (await client.delete(f"{API}/weight/2026-12-02", headers=headers)).status_code == 204
    ov = (await client.get(f"{API}/overview", headers=headers)).json()
    assert ov["last_weight"] == {"day": "2026-12-01", "weight": 81.5}


def _jpeg() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (20, 20), "blue").save(buf, "JPEG")
    return buf.getvalue()


_JPEG = _jpeg()


def _wger_fake(calls: list[str]) -> httpx.MockTransport:
    def page(rows):
        return {"count": len(rows), "next": None, "previous": None, "results": rows}

    data = {
        "/api/v2/version/": "2.4.0",
        "/api/v2/userprofile/": page([{"weight_unit": "kg"}]),
        "/api/v2/language/": page([{"id": 2, "short_name": "en"}, {"id": 6, "short_name": "nl"}]),
        "/api/v2/weightentry/": page(
            [{"id": 1, "date": "2026-11-01", "weight": "80.50"}, {"id": 2, "date": "x"}]
        ),
        "/api/v2/routine/": page([{"id": 7, "name": "5x5", "description": "Sterk"}]),
        "/api/v2/routine/7/structure/": {
            "id": 7,
            "days": [
                {
                    "name": "A",
                    "is_rest": False,
                    "slots": [
                        {
                            "entries": [
                                {
                                    "exercise": 73,
                                    "weight_unit": 1,
                                    "repetition_unit": 1,
                                    "set_nr_configs": [{"iteration": 1, "value": "5"}],
                                    "repetitions_configs": [{"iteration": 1, "value": "5"}],
                                    "weight_configs": [{"iteration": 1, "value": "60.00"}],
                                    "rest_configs": [{"iteration": 1, "value": "180"}],
                                    "rir_configs": [{"iteration": 1, "value": "2"}],
                                }
                            ]
                        },
                        {
                            "entries": [
                                {"exercise": 999, "set_nr_configs": [{"iteration": 1, "value": 3}]},
                                {"exercise": 73, "set_nr_configs": [{"iteration": 1, "value": 3}]},
                            ]
                        },
                    ],
                },
                {"name": "Rust", "is_rest": True, "slots": []},
            ],
        },
        "/api/v2/exerciseinfo/73/": {
            "id": 73,
            "category": {"name": "Chest"},
            "translations": [{"name": "Bench Press", "language": 2}],
        },
        "/api/v2/exerciseinfo/999/": {
            "id": 999,
            "category": {"name": "Legs"},
            "equipment": [{"name": "Barbell"}],
            "muscles": [{"name": "Quadriceps femoris", "name_en": "Quads"}],
            "muscles_secondary": [{"name": "Gluteus maximus", "name_en": "Glutes"}],
            "translations": [
                {"name": "Zercher squat", "language": 2},
                {"name": "Zercher-squat", "language": 6},
            ],
        },
        "/api/v2/workoutsession/": page(
            [
                {
                    "id": "0193-aaaa",
                    "routine": 7,
                    "notes": "Ging goed",
                    "impression": "3",
                    "datetime_start": "2026-11-02T18:00:00+01:00",
                    "datetime_end": "2026-11-02T19:10:00+01:00",
                }
            ]
        ),
        "/api/v2/workoutlog/": page(
            [
                {
                    "id": 1,
                    "session": "0193-aaaa",
                    "exercise": 73,
                    "repetitions": "5",
                    "repetitions_unit": 1,
                    "weight": "135",
                    "weight_unit": 2,
                    "date": "2026-11-02T18:05:00+01:00",
                },
                {
                    "id": 2,
                    "session": None,
                    "exercise": 999,
                    "repetitions": "8",
                    "repetitions_unit": 1,
                    "weight": "70",
                    "weight_unit": 1,
                    "date": "2026-11-05T10:00:00+01:00",
                },
            ]
        ),  # fmt: skip
        "/api/v2/measurement-category/": page([{"id": 3, "name": "Taille", "unit": "cm"}]),
        "/api/v2/measurement/": page(
            [
                {"id": 1, "category": 3, "date": "2026-11-01", "value": "84.5", "notes": ""},
                {"id": 2, "category": 3, "date": "2026-11-08", "value": "84.0", "notes": "ok"},
            ]
        ),
        "/api/v2/gallery/": page(
            [
                {
                    "id": 5,
                    "date": "2026-11-01",
                    "image": "https://wger.example.be/media/gallery/1/voor.jpg",
                    "description": "Start",
                },
                {"id": 6, "date": "2026-11-02", "image": "https://elders.example/x.jpg"},
            ]
        ),
    }

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        assert request.headers["Authorization"] == "Token geheim"
        assert parse_qs(request.url.query.decode()).get("offset", ["0"]) == ["0"]
        if request.url.path == "/media/gallery/1/voor.jpg":
            return httpx.Response(200, content=_JPEG)
        if request.url.path not in data:
            return httpx.Response(404, json={"detail": "Not found."})
        return httpx.Response(200, content=json.dumps(data[request.url.path]))

    return httpx.MockTransport(handler)


async def test_overnemen_uit_wger(client, admin, rt, monkeypatch):
    headers, _ = admin
    calls: list[str] = []
    monkeypatch.setattr(wger, "transport", lambda: _wger_fake(calls))
    body = {"url": "https://wger.example.be", "key": "geheim"}
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["weights"] == 1 and out["routines"] == 1 and out["sessions"] == 2
    assert out["sets"] == 2 and out["exercises"] == 1  # Bench Press = standaard Bankdrukken
    assert out["measures"] == 2 and out["photos"] == 1 and out["skipped"] == 2  # x en elders
    assert out["source"] == {
        "weights": 2, "routines": 1, "sessions": 1, "sets": 2, "measures": 2, "photos": 2
    }  # fmt: skip

    routine = (await client.get(f"{API}/routines", headers=headers)).json()[0]
    assert routine["name"] == "5x5" and routine["days"] == ["A"]
    item = routine["items"][0]
    assert (item["sets"], item["reps"], item["weight"], item["rest_s"]) == (5, "5", 60, 180)
    assert item["rir"] == 2 and item["superset"] == ""
    assert [i["superset"] for i in routine["items"][1:]] == ["A", "A"]
    ex = {e["id"]: e for e in (await client.get(f"{API}/exercises", headers=headers)).json()}
    assert ex[item["exercise_id"]]["name"] == "Bankdrukken"
    zercher = next(e for e in ex.values() if e["own"])
    assert (zercher["name"], zercher["category"], zercher["equipment"]) == (
        "Zercher-squat", "benen", "stang"
    )  # fmt: skip
    assert zercher["muscles"] == ["quadriceps"] and zercher["muscles2"] == ["bilspieren"]
    m = (await client.get(f"{API}/measures", headers=headers)).json()
    assert m[0]["name"] == "Taille" and [v["value"] for v in m[0]["values"]] == [84.5, 84]
    ph = (await client.get(f"{API}/photos", headers=headers)).json()
    assert len(ph) == 1 and ph[0]["note"] == "Start" and ph[0]["day"] == "2026-11-01"

    lst = (await client.get(f"{API}/sessions", headers=headers)).json()["items"]
    assert len(lst) == 2
    s = (await client.get(f"{API}/sessions/{lst[1]['id']}", headers=headers)).json()
    assert s["notes"] == "Ging goed" and s["impression"] == 3 and s["routine_name"] == "5x5"
    assert s["sets"][0]["weight"] == pytest.approx(61.23, abs=0.01)  # 135 lb
    assert (await client.get(f"{API}/weight", headers=headers)).json()[0]["weight"] == 80.5

    # Opnieuw: niets dubbel
    r = await client.post(f"{API}/overnemen/wger", json=body, headers=headers)
    assert r.json()["sessions"] == 0 and r.json()["exercises"] == 0
    assert len((await client.get(f"{API}/sessions", headers=headers)).json()["items"]) == 2
    assert len((await client.get(f"{API}/routines", headers=headers)).json()) == 1
    assert (
        r.json()["photos"] == 1
        and len((await client.get(f"{API}/photos", headers=headers)).json()) == 1
    )
    assert len((await client.get(f"{API}/measures", headers=headers)).json()[0]["values"]) == 2


async def test_wger_fouten(client, admin, rt, monkeypatch):
    headers, _ = admin

    def weiger() -> httpx.MockTransport:
        return httpx.MockTransport(lambda req: httpx.Response(401, json={}))

    monkeypatch.setattr(wger, "transport", weiger)
    r = await client.post(
        f"{API}/overnemen/wger",
        json={"url": "https://w.example.be", "key": "zeergeheim"},
        headers=headers,
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "workouts_wger"
    assert "zeergeheim" not in r.text


async def test_uit_is_404(client, admin, rt):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/workouts/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(f"{API}/exercises", headers=headers)).status_code == 404
