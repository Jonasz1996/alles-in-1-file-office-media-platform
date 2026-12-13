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


async def test_het_hele_platform_een_keer_per_minuut(client, admin, settings, mounted, monkeypatch):
    """Elke node heeft een eigen ronde; het deel voor het hele platform (en de drempels) maar één
    keer per minuut, ook als een tweede node het slot daarna nog krijgt."""
    from app.insights import alerts

    calls: list[datetime] = []
    real = alerts.evaluate

    async def counted(session, now=None):
        calls.append(now)
        return await real(session, now)

    monkeypatch.setattr(alerts, "evaluate", counted)
    now = datetime.now(UTC).replace(second=5)
    await meter.Meter(settings).once(now)
    await meter.Meter(settings).once(now + timedelta(seconds=30))  # een tweede node, zelfde minuut
    assert len(calls) == 1
    await meter.Meter(settings).once(now + timedelta(minutes=1))
    assert len(calls) == 2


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
    # Net onder de drempel (89 bij 90): nog niet weer normaal, geen melding (testronde 8-12:
    # een waarde rond de grens gaf telkens "is weer normaal")
    found, n = await minutes(89.0, now + timedelta(minutes=5))
    assert len(found) == 1 and len(n) == 1
    # Weer normaal (10 % onder de drempel): een melding "resolved", niets meer overschreden
    found, n = await minutes(40.0, now + timedelta(minutes=10))
    assert found == [] and sorted(x.params["state"] for x in n) == ["firing", "resolved"]
    # Gewone gebruiker: 403
    async with maker(settings)() as s:
        await create_user(s, "eva@example.nl", password="geheim-wachtwoord-1")
        await s.commit()
    eva = await login(client, "eva@example.nl")
    assert (await client.get(f"{API}/alerts", headers=eva)).status_code == 403


# --- Eigen bestanden als bron (datasets.py) ------------------------------------------------


def _verkoop() -> bytes:
    """Een CSV zoals Excel in het Nederlands hem bewaart: ";" en een komma als decimaal."""
    today = datetime.now(UTC).date()
    old = today - timedelta(days=45)
    lines = [
        "Datum;Klant;Bedrag;Notitie",
        f"{today:%d-%m-%Y};Acme;1.234,50;eerste",
        f"{today:%d-%m-%Y};Beta;10,5;",
        f"{today:%Y-%m-%d};Acme;5;derde",
        f"{old:%d-%m-%Y};Acme;100;oud",
        ";;;",
    ]
    return "\n".join(lines).encode("cp1252")


async def _bestand(settings, name: str, raw: bytes, mime: str = "text/csv"):
    from app.models import User
    from app.storage import BlobStore

    async with maker(settings)() as s:
        eva = (await s.scalars(select(User).where(User.email == "eva@example.nl"))).first()
        node = await create_file(
            s, eva, name=name, data=raw, mime=mime, blobs=BlobStore(settings.blob_dir)
        )
        await s.commit()
        return str(node.id)


async def test_eigen_csv_als_bron(client, admin, settings, mounted):
    headers, _ = admin
    await data(settings)
    node = await _bestand(settings, "verkoop.csv", _verkoop())
    eva = await login(client, "eva@example.nl")
    r = await client.get(f"{API}/file-sources/{node}", headers=eva)
    assert r.status_code == 200, r.text
    src = r.json()
    assert src["key"] == f"file:{node}" and src["time"] is True and src["label"] == "verkoop.csv"
    assert [m["key"] for m in src["measures"]] == ["count", "sum_c2", "avg_c2"]
    assert src["measures"][1]["label"] == "Som van Bedrag"
    assert [d["key"] for d in src["dims"]] == ["c1", "c3"]

    def q(**kw):
        return {"source": f"file:{node}", "measure": "sum_c2", "hours": None, **kw}

    body = (await client.post(f"{API}/query", headers=eva, json=q(group="c1"))).json()
    assert body["rows"] == [
        {"key": "Acme", "series": None, "value": 1339.5},
        {"key": "Beta", "series": None, "value": 10.5},
    ]
    assert body["total"] == 1350
    body = (await client.post(f"{API}/query", headers=eva, json=q(measure="count"))).json()
    assert body["total"] == 4  # de lege rij telt niet
    # Filter, per maand met een reeks per klant, en vergelijken met de periode ervoor
    body = (await client.post(f"{API}/query", headers=eva, json=q(filters={"c1": ["Beta"]}))).json()
    assert body["total"] == 10.5
    body = (
        await client.post(
            f"{API}/query", headers=eva, json=q(group="time", bucket="month", split="c1")
        )
    ).json()
    assert body["bucket"] == "month"
    assert {(p["series"], p["value"]) for p in body["rows"]} >= {("Beta", 10.5)}
    body = (
        await client.post(f"{API}/query", headers=eva, json=q(hours=24 * 30, compare=True))
    ).json()
    assert body["total"] == 1250 and body["previous"] == 100
    # Fouten: onbekende maat of indeling
    r = await client.post(f"{API}/query", headers=eva, json=q(measure="sum_c1"))
    assert r.json()["detail"]["code"] == "insights_measure_unknown"
    r = await client.post(f"{API}/query", headers=eva, json=q(group="c2"))
    assert r.json()["detail"]["code"] == "insights_dim_unknown"


async def test_eigen_bestand_alleen_voor_wie_het_mag_zien(client, admin, settings, mounted):
    headers, _ = admin
    await data(settings)
    node = await _bestand(settings, "verkoop.csv", _verkoop())
    # De beheerder is geen eigenaar en heeft geen deling: 404, ook in een dashboard
    r = await client.get(f"{API}/file-sources/{node}", headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "insights_file_not_found"
    q = {"source": f"file:{node}", "measure": "count", "hours": None}
    assert (await client.post(f"{API}/query", headers=headers, json=q)).status_code == 404
    tile = {"id": "a", "title": "x", "chart": "kpi", "query": q}
    r = await client.post(f"{API}/dashboards", headers=headers, json={"name": "D", "tiles": [tile]})
    assert r.status_code == 404
    r = await client.post(f"{API}/dashboards/from-file", headers=headers, json={"node_id": node})
    assert r.status_code == 404
    # Geen tabel: een tekstbestand met één regel
    other = await _bestand(settings, "leeg.csv", b"alleen een kop\n")
    eva = await login(client, "eva@example.nl")
    r = await client.get(f"{API}/file-sources/{other}", headers=eva)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "insights_file_unreadable"
    r = await client.get(f"{API}/file-sources/niet-een-id", headers=eva)
    assert r.status_code == 422


async def test_dashboard_uit_bestand_en_xlsx(client, admin, settings, mounted):
    from tests.test_office import xlsx_bytes

    await data(settings)
    mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    node = await _bestand(settings, "prijzen.xlsx", xlsx_bytes(), mime)
    eva = await login(client, "eva@example.nl")
    src = (await client.get(f"{API}/file-sources/{node}", headers=eva)).json()
    assert [m["key"] for m in src["measures"]] == ["count", "sum_c1", "avg_c1"]
    r = await client.post(f"{API}/dashboards/from-file", headers=eva, json={"node_id": node})
    assert r.status_code == 201, r.text
    dashboard = r.json()
    assert dashboard["name"] == "prijzen" and dashboard["filters"]["hours"] is None
    queries = [t["query"] for t in dashboard["tiles"]]
    assert {q["source"] for q in queries} == {f"file:{node}"}
    results = (await client.post(f"{API}/queries", headers=eva, json={"queries": queries})).json()[
        "results"
    ]
    assert all("code" not in r for r in results), results
    assert results[0]["total"] == 2 and results[1]["total"] == 3.75


async def test_meter_blokkeert_niet_op_een_hangende_schijf(settings, monkeypatch):
    """Op de FUSE-mount van het cluster kan statfs lang hangen: de meter wacht hoogstens 2 s,
    start geen tweede meting en laat de event loop vrij (storing 2-12: bestanden en muziek
    vielen om de paar minuten even weg)."""
    import asyncio
    import threading
    import time

    los = threading.Event()
    calls = []

    def hangt(path):
        calls.append(path)
        los.wait(10)
        return {"disk_free": 1.0}

    monkeypatch.setattr(meter, "disk_metrics", hangt)
    m = meter.Meter(settings)
    tikken = 0

    async def tik():
        nonlocal tikken
        while True:
            await asyncio.sleep(0.05)
            tikken += 1

    t = asyncio.create_task(tik())
    start = time.monotonic()
    assert await m.disk() == {}
    assert time.monotonic() - start < 3
    assert tikken >= 20  # de loop draaide door
    assert await m.disk() == {}
    assert len(calls) == 1  # geen tweede meting naast de hangende
    los.set()
    assert await m.disk() == {"disk_free": 1.0}
    t.cancel()


async def test_opslag_delen_en_gebruikers(client, admin, settings, mounted):
    """7-12 (Jonas): prullenbak, oude versies, delen, gebruikers en grootteklassen."""
    from app.models import Share, User, Version

    headers, _ = admin
    eva = await data(settings)
    async with maker(settings)() as s:
        jonas = (await s.scalars(select(User).where(User.role == "admin"))).first()
        eva = await s.get(User, eva.id)
        eva.quota_bytes = 1000
        a = await create_file(s, eva, name="weg.txt", data=b"x" * 30, deleted=True)
        b = await create_file(s, eva, name="v.txt", data=b"vvvvvv")
        s.add(Version(node_id=b.id, blob_id=a.blob_id, size=30, created_at=datetime.now(UTC)))
        s.add(Share(node_id=b.id, owner_id=eva.id, grantee_id=jonas.id, permission="read"))
        s.add(Share(node_id=b.id, owner_id=eva.id, token="t" * 32, permission="read"))
        s.add(Share(node_id=b.id, owner_id=jonas.id, token="u" * 32, password_hash="x"))
        await s.commit()

    async def ask(h, **q):
        r = await client.post(f"{API}/query", headers=h, json={"hours": None, **q})
        assert r.status_code == 200, r.text
        body = r.json()
        return body["total"], {p["key"]: p["value"] for p in body["rows"]}

    assert await ask(headers, source="prullenbak", measure="size", group="user") == (
        30,
        {"Eva": 30},
    )
    assert (await ask(headers, source="versies", measure="size", group="user"))[1] == {"Eva": 30}
    assert (await ask(headers, source="delen", measure="count", group="kind"))[1] == {
        "person": 1,
        "link": 2,
    }
    assert (await ask(headers, source="delen", measure="links", group="protected"))[1] == {
        "protected": 1,
        "open": 1,
    }
    # Per gebruiker: opslag (zonder prullenbak), bestanden, quotum en delen
    assert (await ask(headers, source="gebruikers", measure="used", group="user"))[1] == {
        "Eva": 18,
        "Jonas": 100,
    }
    assert (await ask(headers, source="gebruikers", measure="files", group="user"))[1] == {
        "Eva": 3,
        "Jonas": 1,
    }
    assert (await ask(headers, source="gebruikers", measure="shares", group="user"))[1] == {
        "Eva": 2,
        "Jonas": 1,
    }
    assert (await ask(headers, source="gebruikers", measure="quota"))[0] == 1000
    assert (await ask(headers, source="bestanden", measure="count", group="size_class"))[1] == {
        "lt1mb": 4
    }
    # Eva ziet alleen haar eigen delen en prullenbak, de bron Gebruikers niet
    ev = await login(client, "eva@example.nl")
    assert (await ask(ev, source="delen", measure="count"))[0] == 2
    assert (await ask(ev, source="prullenbak", measure="count"))[0] == 1
    r = await client.post(
        f"{API}/query", headers=ev, json={"source": "gebruikers", "measure": "count", "hours": None}
    )
    assert r.status_code == 403
