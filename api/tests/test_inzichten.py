"""Plugin inzichten (docs/inzichten.md): bronnen, vragen, dashboards en de meter."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.insights import meter
from app.insights import query as iq
from app.main import app
from app.models import InsightSample, SportActivity
from app.plugins import catalog, runtime
from tests.factories import create_file, create_user, maker

pytestmark = pytest.mark.anyio

API = "/api/v1/insights"


@pytest.fixture(autouse=True)
def _lege_cache():
    iq.clear_cache()
    yield
    iq.clear_cache()


@pytest.fixture
async def mounted(settings, client):
    """Alleen de routes van de plugin (zoals de runtime ze koppelt), zonder de meter-taak."""
    r = runtime.Runtime(app, settings)
    r._mount(catalog.by_id()["inzichten"])
    yield r
    r._unmount("inzichten")


async def login(client, email: str) -> dict[str, str]:
    r = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": "geheim-wachtwoord-1"}
    )
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def data(settings):
    """Eva met twee bestanden en een fietstocht, Jonas (beheerder) met één groot bestand."""
    async with maker(settings)() as s:
        from app.models import User

        jonas = (await s.scalars(select(User).where(User.role == "admin"))).first()
        eva = await create_user(
            s, "eva@example.nl", display_name="Eva", password="geheim-wachtwoord-1"
        )
        await create_file(s, eva, name="a.txt", data=b"aaaa")
        await create_file(s, eva, name="b.jpg", data=b"bbbbbbbb", mime="image/jpeg")
        await create_file(s, jonas, name="c.mp4", data=b"c" * 100, mime="video/mp4")
        s.add(
            SportActivity(
                owner_id=eva.id,
                name="Rit",
                sport="ride",
                start_at=datetime.now(UTC),
                distance=42_000.0,
                elapsed=7200.0,
                moving=5400.0,
                gain=300.0,
                loss=300.0,
                efforts={},
                track=b"",
                source=b"",
                source_name="rit.gpx",
                source_fmt="gpx",
                source_sha="0" * 64,
            )
        )
        await s.commit()
        return eva


async def test_uit_geen_routes(client, admin):
    headers, _ = admin
    r = await client.get(f"{API}/sources", headers=headers)
    assert r.status_code == 404


async def test_bronnen_per_rol(client, admin, settings, mounted):
    headers, _ = admin
    await data(settings)
    keys = {s["key"] for s in (await client.get(f"{API}/sources", headers=headers)).json()}
    assert {"systeem", "bestanden", "kijken", "taken", "sport"} <= keys
    eva = await login(client, "eva@example.nl")
    keys = {s["key"] for s in (await client.get(f"{API}/sources", headers=eva)).json()}
    assert "systeem" not in keys and "taken" not in keys and "bestanden" in keys


async def test_bestanden_per_soort_en_alleen_eigen(client, admin, settings, mounted):
    headers, _ = admin
    await data(settings)
    q = {"source": "bestanden", "measure": "size", "group": "type", "hours": None}
    r = await client.post(f"{API}/query", headers=headers, json=q)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["unit"] == "bytes"
    assert {p["key"]: p["value"] for p in body["rows"]} == {"video": 100, "image": 8, "document": 4}
    assert body["total"] == 112
    # Eva ziet alleen haar eigen bestanden
    eva = await login(client, "eva@example.nl")
    body = (await client.post(f"{API}/query", headers=eva, json=q)).json()
    assert body["total"] == 12
    # Per gebruiker (beheerder) en filter op een gebruiker
    body = (await client.post(f"{API}/query", headers=headers, json={**q, "group": "user"})).json()
    assert {p["key"]: p["value"] for p in body["rows"]} == {"Eva": 12, "Jonas": 100}
    body = (
        await client.post(
            f"{API}/query", headers=headers, json={**q, "filters": {"type": ["image", "video"]}}
        )
    ).json()
    assert body["total"] == 108


async def test_per_tijd_en_vergelijken(client, admin, settings, mounted):
    headers, _ = admin
    await data(settings)
    q = {
        "source": "bestanden",
        "measure": "count",
        "group": "time",
        "hours": 24 * 7,
        "split": "type",
        "compare": True,
    }
    body = (await client.post(f"{API}/query", headers=headers, json=q)).json()
    assert body["bucket"] == "day"
    assert sum(p["value"] for p in body["rows"]) == 3
    assert {p["series"] for p in body["rows"]} == {"video", "image", "document"}
    assert body["previous"] == 0
    # Sport per week, in km
    q = {
        "source": "sport",
        "measure": "distance",
        "group": "time",
        "bucket": "week",
        "hours": 24 * 30,
    }
    body = (await client.post(f"{API}/query", headers=headers, json=q)).json()
    assert body["unit"] == "km" and body["total"] == 42


async def test_rechten_en_fouten(client, admin, settings, mounted):
    await data(settings)
    eva = await login(client, "eva@example.nl")
    r = await client.post(
        f"{API}/query", headers=eva, json={"source": "systeem", "measure": "cpu_pct"}
    )
    assert r.status_code == 403
    r = await client.post(f"{API}/query", headers=eva, json={"source": "bestanden", "measure": "x"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "insights_measure_unknown"
    r = await client.post(
        f"{API}/query",
        headers=eva,
        json={"source": "bestanden", "measure": "count", "group": "nee"},
    )
    assert r.status_code == 422
    r = await client.post(
        f"{API}/query", headers=eva, json={"source": "sport", "measure": "count", "hours": None}
    )
    assert r.json()["detail"]["code"] == "insights_period_needed"
    # Meerdere tegels in één verzoek: een fout raakt alleen die tegel
    r = await client.post(
        f"{API}/queries",
        headers=eva,
        json={
            "queries": [
                {"source": "systeem", "measure": "cpu_pct"},
                {"source": "sport", "measure": "count"},
            ]
        },
    )
    results = r.json()["results"]
    assert results[0]["code"] == "insights_admin_only" and results[1]["total"] == 1


async def test_dashboards(client, admin, settings, mounted):
    headers, _ = admin
    await data(settings)
    eva = await login(client, "eva@example.nl")
    lijst = (await client.get(f"{API}/dashboards", headers=eva)).json()
    ids = {d["id"] for d in lijst}
    assert "std-opslag" in ids and "std-systeem" not in ids
    std = (await client.get(f"{API}/dashboards/std-opslag", headers=eva)).json()
    assert std["standard"] and std["tiles"]
    assert (await client.get(f"{API}/dashboards/std-systeem", headers=eva)).status_code == 404
    # Elke standaardtegel is een geldige vraag voor de beheerder
    for d in (await client.get(f"{API}/dashboards", headers=headers)).json():
        full = (await client.get(f"{API}/dashboards/{d['id']}", headers=headers)).json()
        r = await client.post(
            f"{API}/queries", headers=headers, json={"queries": [t["query"] for t in full["tiles"]]}
        )
        assert r.status_code == 200
        assert all("code" not in x for x in r.json()["results"]), (d["id"], r.json())
    # Kopie maken, wijzigen, delen mag Eva niet
    r = await client.post(
        f"{API}/dashboards", headers=eva, json={"name": "Mijn", "copy_of": "std-opslag"}
    )
    assert r.status_code == 201, r.text
    mine = r.json()
    assert mine["mine"] and len(mine["tiles"]) == len(std["tiles"])
    r = await client.put(
        f"{API}/dashboards/{mine['id']}",
        headers=eva,
        json={"name": "Anders", "tiles": mine["tiles"][:1]},
    )
    assert r.status_code == 200 and r.json()["name"] == "Anders" and len(r.json()["tiles"]) == 1
    r = await client.put(
        f"{API}/dashboards/{mine['id']}", headers=eva, json={"name": "Anders", "shared": True}
    )
    assert r.status_code == 403
    # Een tegel met een bron voor de beheerder kan Eva niet bewaren
    tile = {"id": "x", "chart": "kpi", "query": {"source": "systeem", "measure": "cpu_pct"}}
    r = await client.put(
        f"{API}/dashboards/{mine['id']}", headers=eva, json={"name": "A", "tiles": [tile]}
    )
    assert r.status_code == 403
    # De beheerder ziet Eva's dashboard niet; een gedeeld van de beheerder ziet Eva wel
    assert (await client.get(f"{API}/dashboards/{mine['id']}", headers=headers)).status_code == 404
    r = await client.post(
        f"{API}/dashboards",
        headers=headers,
        json={"name": "Voor iedereen", "shared": True, "copy_of": "std-media"},
    )
    shared = r.json()
    seen = (await client.get(f"{API}/dashboards/{shared['id']}", headers=eva)).json()
    assert seen["shared"] and not seen["mine"]
    assert (await client.delete(f"{API}/dashboards/{shared['id']}", headers=eva)).status_code == 403
    assert (await client.delete(f"{API}/dashboards/{mine['id']}", headers=eva)).status_code == 204


async def test_meter_meten_samenvatten_opruimen(client, admin, settings, mounted):
    headers, _ = admin
    m = meter.Meter(settings)
    now = datetime.now(UTC)
    await m.once(now)
    async with maker(settings)() as s:
        rows = (await s.scalars(select(InsightSample))).all()
    metrics = {(r.node, r.metric) for r in rows}
    assert ("*", "db_bytes") in metrics and ("*", "files") in metrics
    assert (settings.node_name, "disk_pct") in metrics
    # Een vorig uur samenvatten en oude punten opruimen
    hour = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    old = now - timedelta(days=3)
    async with maker(settings)() as s:
        for minute, value in ((5, 10.0), (35, 30.0)):
            await meter.store(s, hour + timedelta(minutes=minute), "n1", {"cpu_pct": value})
        await meter.store(s, meter.minute_of(old), "n1", {"cpu_pct": 99.0})
        await meter.summarize(s, hour)
        await meter.prune(s, now)
        await s.commit()
        h = (
            await s.scalars(
                select(InsightSample).where(InsightSample.res == "h", InsightSample.node == "n1")
            )
        ).all()
        assert [(r.metric, r.value) for r in h] == [("cpu_pct", 20.0)]
        assert not (await s.scalars(select(InsightSample).where(InsightSample.value == 99.0))).all()
    # En zichtbaar via de bron Systeem
    q = {"source": "systeem", "measure": "cpu_pct", "group": "time", "split": "node", "hours": 24}
    body = (await client.post(f"{API}/query", headers=headers, json=q)).json()
    assert {p["series"] for p in body["rows"]} >= {"n1"}
    assert body["bucket"] == "hour"


async def test_drempels_en_meldingen(client, admin, settings, mounted):
    from app.insights import alerts
    from app.models import Notification

    headers, _ = admin
    r = await client.get(f"{API}/alerts", headers=headers)
    assert r.status_code == 200
    assert {x["id"] for x in r.json()["rules"]} >= {"mem", "cpu", "disk"}
    rule = {
        "id": "mem",
        "name": "Geheugen",
        "metric": "mem_pct",
        "how": "avg",
        "op": ">",
        "threshold": 90,
        "minutes": 5,
    }
    r = await client.put(f"{API}/alerts", headers=headers, json={"rules": [rule]})
    assert r.status_code == 200 and len(r.json()["rules"]) == 1
    r = await client.put(
        f"{API}/alerts", headers=headers, json={"rules": [{**rule, "metric": "nee"}]}
    )
    assert r.status_code == 422
    now = datetime.now(UTC)

    async def minutes(value: float, until: datetime) -> list:
        async with maker(settings)() as s:
            for i in range(5):
                at = meter.minute_of(until - timedelta(minutes=i))
                await meter.store(s, at, "n1", {"mem_pct": value})
                await meter.store(s, at, "n2", {"mem_pct": 50.0})
            found = await alerts.evaluate(s, until)
            await s.commit()
            n = (await s.scalars(select(Notification).where(Notification.kind == "insight"))).all()
            return found, n

    found, n = await minutes(97.0, now)
    assert [(f.rule, f.node) for f in found] == [("mem", "n1")]
    assert len(n) == 1 and n[0].params["state"] == "firing" and n[0].params["value"] == "97%"
    # Nog steeds te hoog: geen tweede melding
    found, n = await minutes(98.0, now + timedelta(minutes=1))
    assert len(found) == 1 and len(n) == 1
    body = (await client.get(f"{API}/alerts", headers=headers)).json()
    assert body["firing"][0]["node"] == "n1"
    # Weer normaal: een melding "resolved", niets meer overschreden
    found, n = await minutes(40.0, now + timedelta(minutes=10))
    assert found == [] and sorted(x.params["state"] for x in n) == ["firing", "resolved"]
    # Gewone gebruiker: 403
    async with maker(settings)() as s:
        await create_user(s, "eva@example.nl", password="geheim-wachtwoord-1")
        await s.commit()
    eva = await login(client, "eva@example.nl")
    assert (await client.get(f"{API}/alerts", headers=eva)).status_code == 403
