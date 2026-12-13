"""Sport: FIT-bestanden, meer sporten en activiteiten zonder kaart (FIT/TCX van binnen, zelf
ingevoerd)."""

from __future__ import annotations

import gzip
import io
import zipfile
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.routers.sport import Sport
from app.sport import fit, service, track
from app.sport.parse import ParseError, parse
from tests.sport import fitfile
from tests.sport.test_sport_core import line

START = datetime(2026, 5, 1, 7, 3, 0, tzinfo=UTC)
TZ = ZoneInfo("Europe/Brussels")


def _pts(n=300, **kw):
    return line(n, **kw)


def test_sporten_gelijk_in_api_en_kern():
    assert tuple(Sport.__args__) == track.SPORTS
    assert all(len(k) <= 8 for k in track.SPORTS)  # sport_activity.sport is String(8)
    assert set(track.NOUNS) == set(track.SPORTS)


@pytest.mark.parametrize(
    ("hint", "sport"),
    [
        ("Running", "run"),
        ("Trail", "trail"),
        ("TrailRun", "trail"),
        ("Cycling (Sport)", "ride"),
        ("Cycling (Transport)", "ride"),
        ("Cycling (Virtual)", "vride"),
        ("VirtualRide", "vride"),
        ("Mountain Biking", "mtb"),
        ("Mountain Biking (Electric)", "emtb"),
        ("EBikeRide", "ebike"),
        ("GravelRide", "gravel"),
        ("Mountaineering", "mountain"),
        ("Hiking", "hike"),
        ("Walking", "walk"),
        ("Open Water Swimming", "oswim"),
        ("Skiing (Alpine)", "ski"),
        ("Skiing (Cross Country)", "xcski"),
        ("NordicSki", "xcski"),
        ("Snowshoes", "snowshoe"),
        ("Ice Skating", "skate"),
        ("Inline Skating", "inline"),
        ("Kayaking (Whitewater)", "kayak"),
        ("Canoeing (Whitewater)", "canoe"),
        ("Standup Paddleboarding", "sup"),
        ("Windsurfing", "windsurf"),
        ("Paragliding", "glide"),
        ("Triathlon", "tri"),
        ("Swimrun", "swimrun"),
        ("Tennis (Outdoor)", "tennis"),
        ("Padel (Outdoor)", "padel"),
        ("Rowing", "row"),
        ("Halfbike", "ride"),
        ("WeightTraining", "fitness"),
        ("Yoga", "yoga"),
        ("9", "run"),
        ("mtb", "mtb"),
    ],
)
def test_sport_uit_de_naam(hint, sport):
    assert track.guess_sport(hint) == sport


def test_records_per_familie():
    assert track.family("trail") == "run" and "vrun" in track.members("run")
    assert track.family("ebike") == "ebike" and "ride" not in track.members("ebike")
    assert track.family("swim") is None


def test_fit_met_gps():
    data = fitfile.activity(START, _pts(300), pause_after=150)
    assert fit.is_fit(data)
    p = parse(data)
    assert p.fmt == "fit" and p.sport_hint == "run"
    assert len(p.points) == 300
    first = p.points[0]
    assert abs(first.lat - 51.0) < 1e-6 and abs(first.lon - 4.0) < 1e-6
    assert first.ele == pytest.approx(100.0, abs=0.2)
    assert first.hr == 150 and first.cad == 80 and first.power == 200
    assert first.time == START
    assert p.points[151].seg_start and not p.points[150].seg_start
    assert p.summary is not None and p.summary.calories == 321


def test_fit_big_endian_en_subsport():
    data = fitfile.activity(START, _pts(50), sport=2, sub=8, big=True)
    p = parse(data)
    assert p.sport_hint == "mtb" and len(p.points) == 50
    assert p.points[10].time == START + timedelta(seconds=10)


def test_fit_korte_tijdstempels():
    w = fitfile.Writer()
    t0 = fitfile.ts(START)
    w.define(0, 20, fitfile.RECORD)
    w.data(0, fitfile.RECORD, [t0, fitfile.semi(51.0), fitfile.semi(4.0), 3000, 120, 80, 0, 0])
    fields = fitfile.RECORD[1:]
    w.define(1, 20, fields)
    for sec in range(1, 40):
        lat = 51.0 + sec * 3 / 111_195.0
        w.compressed(1, (t0 + sec) & 0x1F, fields,
                     [fitfile.semi(lat), fitfile.semi(4.0), 3000, 120, 80, 0, 0])  # fmt: skip
    p = parse(w.bytes())
    assert len(p.points) == 40
    assert [pt.time for pt in p.points] == [START + timedelta(seconds=s) for s in range(40)]


def test_fit_afgekapt_geeft_wat_er_is():
    data = fitfile.activity(START, _pts(200))
    p = parse(data[: len(data) // 2])
    assert 50 < len(p.points) < 200


def test_geen_fit():
    for data in (b"\x0e\x10" + b"\x00" * 6 + b".FIX" + b"\x00" * 20, b".FIT"):
        with pytest.raises(ParseError):
            parse(data)


def test_fit_binnen_zonder_gps_wordt_activiteit_zonder_kaart():
    data = fitfile.indoor(START, seconds=3600, meters=30_000)
    built = service.build(uuid4(), "rollers.fit", data, TZ)
    row = built.row
    assert row.points == 0 and row.preview == ""
    assert row.sport == "vride" and row.source_fmt == "fit"
    assert row.distance == pytest.approx(30_000) and row.elapsed == 3600
    assert row.moving == 3540 and row.calories == 500 and row.avg_hr == 135
    assert row.name == "Ochtendbinnenrit" and row.day == START.astimezone(TZ).date()
    # Herrekenen (andere sport) laat de cijfers staan
    row.sport = "ride"
    service.reanalyse(row)
    assert row.distance == pytest.approx(30_000)
    series, splits, fixed = service.detail_series(row)
    assert series["lat"] == [] and series["ele"] is None and splits == [] and fixed == 0


def test_tcx_van_de_loopband_zonder_gps():
    tcx = (
        b'<?xml version="1.0"?><TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/'
        b'TrainingCenterDatabase/v2"><Activities><Activity Sport="Running"><Id>x</Id>'
        b'<Lap StartTime="2026-05-01T07:03:00Z"><TotalTimeSeconds>1200</TotalTimeSeconds>'
        b"<DistanceMeters>4000</DistanceMeters><Calories>300</Calories>"
        b"<AverageHeartRateBpm><Value>150</Value></AverageHeartRateBpm>"
        b"<MaximumHeartRateBpm><Value>170</Value></MaximumHeartRateBpm>"
        b"<Track><Trackpoint><Time>2026-05-01T07:03:00Z</Time><HeartRateBpm><Value>140</Value>"
        b"</HeartRateBpm></Trackpoint></Track></Lap>"
        b'<Lap StartTime="2026-05-01T07:23:00Z"><TotalTimeSeconds>600</TotalTimeSeconds>'
        b"<DistanceMeters>2000</DistanceMeters>"
        b"<AverageHeartRateBpm><Value>160</Value></AverageHeartRateBpm></Lap>"
        b"</Activity></Activities></TrainingCenterDatabase>"
    )
    row = service.build(uuid4(), "loopband.tcx", tcx, TZ).row
    assert row.points == 0 and row.sport == "run"
    assert row.distance == 6000 and row.elapsed == 1800 and row.calories == 300
    assert row.avg_hr == pytest.approx((150 * 1200 + 160 * 600) / 1800)
    assert row.max_hr == 170


def test_fit_in_zip_en_gz():
    data = fitfile.activity(START, _pts(100))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("activities/1.fit.gz", gzip.compress(data))
        zf.writestr("activities/2.fit", fitfile.activity(START + timedelta(days=1), _pts(80)))
    entries = list(service.zip_entries(io.BytesIO(buf.getvalue())))
    assert [e[0] for e in entries] == ["1.fit.gz", "2.fit"]
    row = service.build(uuid4(), "1.fit.gz", entries[0][1], TZ).row
    assert row.points == 100 and row.calories == 321 and row.source_fmt == "fit"


def test_zelf_invoeren():
    m = service.Manual(sport="swim", start=START, elapsed=1800, distance=1500, calories=400)
    row = service.manual(uuid4(), m, TZ)
    assert row.source_fmt == "manual" and row.source_sha.startswith("manual:")
    assert row.moving == 1800 and row.points == 0
    assert row.name == "Ochtendzwemsessie"


def uuid4():
    import uuid

    return uuid.uuid4()


# --- via de API -------------------------------------------------------------------------------

API = "/api/v1/sport"


@pytest.mark.anyio
async def test_api_fit_en_zelf_invoeren(client, admin):
    from tests.sport.test_sport_api import _import

    jonas, _ = admin
    [res] = await _import(
        client, jonas, "rit.fit", fitfile.activity(START, _pts(400), sport=2, sub=46)
    )
    assert res["status"] == "new", res
    r = await client.get(f"{API}/activities/{res['id']}", headers=jonas)
    act = r.json()
    assert act["sport"] == "gravel" and act["source_fmt"] == "fit" and act["calories"] == 321
    assert len(act["series"]["lat"]) == 400 and act["series"]["power"][5] == 200
    r = await client.get(f"{API}/activities/{res['id']}/file", headers=jonas)
    assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.ant.fit"
    assert r.content[8:12] == b".FIT"
    # De cijfers van een activiteit met route komen uit de route
    r = await client.patch(f"{API}/activities/{res['id']}", json={"distance": 5}, headers=jonas)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sport_has_track"

    body = {
        "sport": "padel",
        "start_at": "2026-05-02T19:30",
        "elapsed": 5400,
        "calories": 650,
        "avg_hr": 128,
        "notes": "Met Ines",
    }
    r = await client.post(f"{API}/activities", json=body, headers=jonas)
    assert r.status_code == 201, r.text
    man = r.json()
    assert man["name"] == "Avondpadelmatch" and man["source_fmt"] == "manual"
    assert man["moving"] == 5400 and man["distance"] == 0 and man["points"] == 0
    assert man["start_at"].startswith("2026-05-02T17:30") and man["day"] == "2026-05-02"
    assert man["series"]["lat"] == [] and man["splits"] == []
    r = await client.get(f"{API}/activities/{man['id']}/file", headers=jonas)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "sport_no_file"

    r = await client.patch(
        f"{API}/activities/{man['id']}",
        json={"elapsed": 3600, "distance": 2500, "calories": None, "sport": "tennis"},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    man = r.json()
    assert man["elapsed"] == 3600 and man["moving"] == 3600 and man["distance"] == 2500
    assert man["calories"] is None and man["sport"] == "tennis" and man["avg_hr"] == 128

    r = await client.get(f"{API}/activities?sport=tennis", headers=jonas)
    assert [i["id"] for i in r.json()["items"]] == [man["id"]]
    r = await client.get(f"{API}/stats?year=2026", headers=jonas)
    per = {t["key"]: t for t in r.json()["per_sport"]}
    assert per["tennis"]["count"] == 1 and per["gravel"]["count"] == 1

    r = await client.post(f"{API}/activities", json={**body, "sport": "curling"}, headers=jonas)
    assert r.status_code == 422


@pytest.mark.anyio
async def test_api_records_over_de_familie(client, admin):
    from tests.sport.test_sport_api import _import
    from tests.sport.test_sport_core import gpx

    jonas, _ = admin
    [a] = await _import(client, jonas, "trail.gpx", gpx(line(1200, speed=4.0), kind="TrailRun"))
    [b] = await _import(
        client, jonas, "weg.gpx", gpx(line(1200, speed=3.5), name="Weg", kind="running")
    )
    assert a["status"] == b["status"] == "new"
    r = await client.get(f"{API}/records?sport=run", headers=jonas)
    km1 = next(row for row in r.json()["rows"] if row["distance"] == 1000)
    assert [e["id"] for e in km1["best"]] == [a["id"], b["id"]]
    r = await client.get(f"{API}/records?sport=swim", headers=jonas)
    assert r.json()["rows"] == []


@pytest.mark.anyio
async def test_migratie_gelijk_aan_model(settings):
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db import get_engine
    from app.models import Base

    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "sport_activity" in repr(c)] == []
