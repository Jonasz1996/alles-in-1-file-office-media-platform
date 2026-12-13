"""Meldingscentrum (plugin meldingen; app/meldingen.py, routers/meldingen.py). De centrale ntfy is
nagebootst met een httpx.MockTransport: twee kanalen, media en clusterforge."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app import meldingen as ml
from app import plugins
from app.main import app
from app.plugins import catalog, runtime
from tests.factories import create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/meldingen"
T0 = 1765180000


def test_manifest():
    p = catalog.by_id()["meldingen"]
    assert p.builtin and p.default_on and p.migrations == ("0059",)
    assert p.tasks == ("app.meldingen:loop",) and p.menu == "communicatie"


def test_kanalen_lezen():
    k = ml.parse_kanalen("media=Media, clusterforge=ClusterForge ; vaultx,slecht topic!, media")
    assert [(x.topic, x.name) for x in k] == [
        ("media", "Media"),
        ("clusterforge", "ClusterForge"),
        ("vaultx", "vaultx"),
    ]


def test_probleem_id():
    m = ml.incoming({"id": "a", "event": "message", "time": T0, "title": "Media down",
                     "sequence_id": "media-down", "priority": 5})  # fmt: skip
    assert m and m.sleutel == "media-down" and not m.opgelost and m.priority == 5
    # Zonder sequence_id: tag id:..., anders de titel zonder "Opgelost:"
    m = ml.incoming({"id": "b", "event": "message", "time": T0, "tags": ["id:disk-n1"]})
    assert m and m.sleutel == "disk-n1"
    a = ml.incoming({"id": "c", "event": "message", "time": T0, "title": "Back-up mislukt"})
    b = ml.incoming(
        {"id": "d", "event": "message", "time": T0, "title": "Opgelost: Back-up mislukt"}
    )
    assert a and b and a.sleutel == b.sleutel and b.opgelost and not a.opgelost
    assert ml.incoming({"id": "e", "event": "keepalive", "time": T0}) is None
    d = ml.incoming({"id": "f", "event": "message_delete", "time": T0, "sequence_id": "x"})
    assert d and d.opgelost and d.delete


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def ntfy(monkeypatch):
    topics: dict[str, list[dict]] = {"media": [], "clusterforge": []}
    seen: dict = {"requests": [], "topics": topics, "down": False}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["requests"].append(request)
        if seen["down"]:
            raise httpx.ConnectError("plat")
        if request.headers.get("Authorization") != "Bearer lees":
            return httpx.Response(403)
        topic = request.url.path.strip("/").split("/")[0]
        items = topics.get(topic, [])
        since = request.url.params.get("since")
        ids = [b["id"] for b in items]
        start = ids.index(since) + 1 if since in ids else 0
        body = "\n".join(json.dumps(b) for b in items[start:])
        return httpx.Response(200, text=body + "\n" if body else "")

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(ml.httpx, "AsyncClient", client)
    return seen


def msg(i: int, topic: str, title: str, prio: int, seq: str = "", tags=(), event="message"):
    out = {"id": f"{topic}{i}", "event": event, "time": T0 + i, "topic": topic, "title": title,
           "message": title + " (tekst)", "priority": prio, "tags": list(tags)}  # fmt: skip
    if seq:
        out["sequence_id"] = seq
    return out


async def setup(settings, **opts):
    async with maker(settings)() as s:
        await plugins.store(
            s, "meldingen", options={"token": "lees", "url": "http://ntfy.test", **opts}
        )


async def test_statusbord_bundelen_opgelost_gelezen(client, admin, settings, rt, ntfy):
    headers, _ = admin
    await setup(settings)
    media, cf = ntfy["topics"]["media"], ntfy["topics"]["clusterforge"]
    cf.append(msg(1, "clusterforge", "Media down", 5, "media-down"))
    cf.append(msg(2, "clusterforge", "Media down", 5, "media-down"))  # herhaling
    media.append(msg(1, "media", "Import mislukt", 4, "import"))
    media.append(msg(2, "media", "Back-up gelukt", 1))
    r = await client.post(f"{API}/vernieuwen", headers=headers)
    assert r.status_code == 200 and r.json() == {"new": 4, "errors": {}}, r.text
    # Nog eens: niets nieuws (since = laatste id)
    assert (await client.post(f"{API}/vernieuwen", headers=headers)).json()["new"] == 0

    board = (await client.get(API, headers=headers)).json()
    by = {k["topic"]: k for k in board["kanalen"]}
    assert by["clusterforge"]["state"] == "down" and by["clusterforge"]["open"] == 1
    assert by["media"]["state"] == "problem" and by["media"]["open"] == 1
    assert board["unread"] == 2  # de herhaling telt één keer, "gelukt" (1) nooit

    items = (await client.get(f"{API}/problemen", headers=headers)).json()["items"]
    down = next(p for p in items if p["sleutel"] == "media-down")
    assert down["count"] == 2 and down["open"] and down["unread"]
    gelukt = next(p for p in items if p["title"] == "Back-up gelukt")
    assert not gelukt["open"] and not gelukt["unread"]
    # Filteren op niveau en kanaal, sorteren op prioriteit
    r = await client.get(f"{API}/problemen?prio=5,4&sort=prio", headers=headers)
    assert [p["priority"] for p in r.json()["items"]] == [5, 4]
    r = await client.get(f"{API}/problemen?kanaal=media&staat=open", headers=headers)
    assert [p["title"] for p in r.json()["items"]] == ["Import mislukt"]

    # Gelezen per probleem, dan weer ongelezen
    await client.post(f"{API}/gelezen", json={"ids": [down["id"]]}, headers=headers)
    assert (await client.get(API, headers=headers)).json()["unread"] == 1
    await client.post(f"{API}/gelezen", json={"ids": [down["id"]], "read": False}, headers=headers)
    assert (await client.get(API, headers=headers)).json()["unread"] == 2
    # Alles als gelezen; een herhaling daarna maakt hem weer ongelezen
    await client.post(f"{API}/gelezen", json={"all": True}, headers=headers)
    assert (await client.get(API, headers=headers)).json()["unread"] == 0
    cf.append(msg(int(__import__("time").time()) - T0 + 60, "clusterforge", "Media down", 5,
                  "media-down"))  # fmt: skip
    await client.post(f"{API}/vernieuwen", headers=headers)
    assert (await client.get(API, headers=headers)).json()["unread"] == 1

    # Opgelost met dezelfde ID sluit het probleem; het bord wordt groen
    cf.append(msg(int(__import__("time").time()) - T0 + 120, "clusterforge",
                  "Opgelost: Media down", 1, "media-down", ["opgelost"]))  # fmt: skip
    await client.post(f"{API}/vernieuwen", headers=headers)
    by = {k["topic"]: k for k in (await client.get(API, headers=headers)).json()["kanalen"]}
    assert by["clusterforge"]["state"] == "ok" and by["clusterforge"]["open"] == 0
    detail = (await client.get(f"{API}/problemen/{down['id']}", headers=headers)).json()
    assert detail["probleem"]["open"] is False and detail["berichten"][0]["opgelost"]
    assert len(detail["berichten"]) == 4


async def test_server_plat_en_rechten(client, admin, settings, rt, ntfy):
    headers, _ = admin
    await setup(settings)
    ntfy["down"] = True
    r = await client.post(f"{API}/vernieuwen", headers=headers)
    assert r.json()["errors"] == {"media": "unreachable", "clusterforge": "unreachable"}
    board = (await client.get(API, headers=headers)).json()
    assert {k["state"] for k in board["kanalen"]} == {"unknown"}
    assert {k["detail"] for k in board["kanalen"]} == {"ConnectError: plat"}

    # Online-test 13/12: wat de server zegt komt mee (ntfy-JSON, of de status van een proxy)
    ntfy["down"] = False
    await setup(settings, token="fout")
    r = await client.post(f"{API}/vernieuwen", headers=headers)
    assert r.json()["errors"] == {"media": "auth", "clusterforge": "auth"}
    board = (await client.get(API, headers=headers)).json()
    assert {k["detail"] for k in board["kanalen"]} == {"HTTP 403"}
    resp = httpx.Response(
        403,
        json={"code": 40301, "http": 403, "error": "forbidden"},
        request=httpx.Request("GET", "http://x"),
    )
    assert ml.error_detail(resp) == "HTTP 403: forbidden (40301)"
    html = httpx.Response(
        502, text="<html>Bad gateway</html>", headers={"content-type": "text/html"}
    )
    assert ml.error_detail(html) == "HTTP 502"
    await setup(settings)
    assert (await client.post(f"{API}/vernieuwen", headers=headers)).json()["errors"] == {}
    board = (await client.get(API, headers=headers)).json()
    assert {k["detail"] for k in board["kanalen"]} == {None}

    async with maker(settings)() as s:
        await create_user(s, "gebruiker@example.nl")
        await s.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "gebruiker@example.nl", "password": "lang-genoeg-123"}
    )
    user = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(API, headers=user)).status_code == 403
    await setup(settings, iedereen=True)
    assert (await client.get(API, headers=user)).status_code == 200


async def test_een_kapot_bericht_houdt_het_kanaal_niet_tegen(
    client, admin, settings, rt, ntfy, monkeypatch
):
    """Testronde 13/12: sinds 8/12 kwam er niets meer binnen. Eén bericht dat niet in de database
    past (hier: een fout bij opslaan) mag de berichten erna niet tegenhouden; het bord toont het
    laatste bericht en een kanaal dat lang stil is geeft één melding in het belletje."""
    headers, _ = admin
    await setup(settings, stil_uren=1)
    media = ntfy["topics"]["media"]
    media.append(msg(1, "media", "Gif\x00tig", 4, "nul"))  # NUL-teken: PostgreSQL weigert dat
    media.append(msg(2, "media", "Kapot", 4, "kapot"))
    media.append(msg(3, "media", "Daarna", 4, "daarna"))
    real = ml.store

    async def store(session, kanaal, m):
        if m.sleutel == "kapot":
            raise RuntimeError("database zegt nee")
        return await real(session, kanaal, m)

    monkeypatch.setattr(ml, "store", store)
    r = await client.post(f"{API}/vernieuwen", headers=headers)
    assert r.json() == {"new": 2, "errors": {}}, r.text
    items = (await client.get(f"{API}/problemen", headers=headers)).json()["items"]
    assert sorted(p["title"] for p in items) == ["Daarna", "Giftig"]
    board = (await client.get(API, headers=headers)).json()
    by = {k["topic"]: k for k in board["kanalen"]}
    assert by["media"]["last_at"] and not by["media"]["silent"]
    assert by["clusterforge"]["last_at"] is None

    # Lang stil: het kanaal gaf nooit iets en we kijken al 2 uur → één waarschuwing
    async with maker(settings)() as s:
        status = await ml.poll_status(s)
        old = (datetime.now(UTC) - timedelta(hours=2)).isoformat()
        status["clusterforge"].update(since=old, received_at=None)
        await ml._save_status(s, status)
    await client.post(f"{API}/vernieuwen", headers=headers)
    await client.post(f"{API}/vernieuwen", headers=headers)
    by = {k["topic"]: k for k in (await client.get(API, headers=headers)).json()["kanalen"]}
    assert by["clusterforge"]["silent"] and by["clusterforge"]["silent_hours"] >= 2
    notes = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    stil = [n for n in notes if n["kind"] == "meldingen_stil"]
    assert len(stil) == 1 and stil[0]["params"]["kanaal"] == "ClusterForge"


async def test_een_hangende_ronde_wordt_afgebroken(settings, monkeypatch):
    """Na een herstart of failover bleef een ronde hangen (bv. een databaseverbinding naar een
    primaire die weg is): de lus breekt ze af en gaat verder."""
    import asyncio

    rounds = []

    async def hang(maker_, cfg):
        rounds.append(1)
        await asyncio.sleep(3600)

    monkeypatch.setattr(ml, "_round", hang)
    monkeypatch.setattr(ml, "ROUND_TIMEOUT", 0.05)
    monkeypatch.setattr(ml, "POLL_S", 0.01)
    monkeypatch.setattr(
        ml, "current", lambda: ml.Config("http://x", "", ml.parse_kanalen("a"), False)
    )
    real_sleep = asyncio.sleep

    async def quick(s):
        await real_sleep(min(s, 0.01))

    monkeypatch.setattr(ml.asyncio, "sleep", quick)
    task = asyncio.create_task(ml.loop(settings))
    for _ in range(100):
        await real_sleep(0.02)
        if len(rounds) >= 3:
            break
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert len(rounds) >= 3
