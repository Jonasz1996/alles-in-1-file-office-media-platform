"""Meldingen naar de centrale ntfy (plugin ntfy-media, docs/ntfy-media.md): env of plugin,
alleen meldingen over het platform, ontdubbelen, "opgelost", update, wachtrij, testmelding."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from app import notify, ntfy_media, plugins
from app.db import get_engine
from app.main import app
from app.plugins import catalog, runtime
from tests.factories import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/admin/ntfy-media"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for k in ("NTFY_URL", "NTFY_TOKEN", "NTFY_TOPIC"):
        monkeypatch.delenv(k, raising=False)
    plugins.reset_cache()
    ntfy_media._sent.clear()
    ntfy_media._queue.clear()
    yield
    plugins.reset_cache()
    ntfy_media._sent.clear()
    ntfy_media._queue.clear()


@pytest.fixture
def sent(monkeypatch):
    out: list[tuple[ntfy_media.Config, ntfy_media.Message]] = []
    up = {"ok": True}

    async def fake(cfg, msg):
        if not up["ok"]:
            return False, "ConnectError"
        out.append((cfg, msg))
        return True, "ok"

    monkeypatch.setattr(ntfy_media, "post", fake)
    return out, up


def test_manifest_en_config(monkeypatch):
    p = catalog.by_id()["ntfy-media"]
    assert p.builtin and p.default_on and not p.migrations
    assert p.tasks == ("app.ntfy_media:loop",)
    state = plugins.current()
    cfg = ntfy_media.config(state)
    # Geen standaardadres meer (publieke release): zonder optie en zonder NTFY_URL uit
    assert not cfg.on and cfg.url == "" and cfg.topic == "media"
    assert ntfy_media.forward(state, None, [], "disk", {"node": "n1", "percent": 95}, None) is None
    monkeypatch.setenv("NTFY_TOKEN", "tk")
    monkeypatch.setenv("NTFY_URL", "http://ntfy.test/")
    cfg = ntfy_media.config(state)
    assert cfg.on and cfg.url == "http://ntfy.test" and cfg.source == "env"
    # Persoonlijke meldingen gaan nooit naar ntfy
    for kind in ("share", "quota", "new_device", "chat", "comment"):
        assert ntfy_media.message_of(kind, {"name": "geheim.pdf"}, "/x") is None
    v = ntfy_media.message_of("virus", {"name": "geheim.pdf", "virus": "Eicar"}, None)
    assert v and "geheim" not in v.body and v.priority == 4


async def test_ontdubbelen_opgelost_en_wachtrij(settings, sent, monkeypatch):
    out, up = sent
    bind = get_engine(settings)
    cfg = ntfy_media.Config("http://n", "tk", "media", 3, "https://media.test")
    fire = {"name": "CPU", "node": "n1", "value": "95 %", "state": "firing"}
    calm = {**fire, "state": "resolved", "value": "10 %"}

    async def send(kind, params):
        msg = ntfy_media.message_of(kind, params, "/inzichten")
        return await ntfy_media.deliver(cfg, bind, msg, resolved=ntfy_media.resolves(kind, params))

    assert not await send("insight", calm)  # nooit gemeld: geen "opgelost"
    assert await send("insight", fire)
    assert not await send("insight", fire)  # binnen het uur: niet nog eens
    assert await send("insight", calm)
    # Centraal meldingsysteem: drempel = waarschuwing (3), opgelost = 1 met de tag opgelost
    assert [m.priority for _, m in out] == [3, 1]
    assert out[-1][1].tags[0] == "opgelost" and out[-1][1].key == out[0][1].key
    assert ntfy_media.sequence_id(out[0][1].key) == "media-insight-CPU-n1"
    # Backup: gelukt alleen na een mislukte, en de stand overleeft het proces (database)
    assert not await send("backup", {"state": "done"})
    assert await send("backup", {"state": "failed"})
    ntfy_media._sent.clear()
    assert await send("backup", {"state": "done"})
    # Onder de minimale prioriteit: niet sturen
    low = ntfy_media.Config("http://n", "tk", "media", 4, "")
    n = len(out)
    await ntfy_media.deliver(low, bind, ntfy_media.test_message())
    assert len(out) == n
    # ntfy plat: wachtrij, later opnieuw
    up["ok"] = False
    assert not await ntfy_media.deliver(cfg, bind, ntfy_media.test_message())
    assert len(ntfy_media._queue) == 1
    up["ok"] = True
    assert await ntfy_media.retry() == 1 and not ntfy_media._queue


async def test_update_een_keer_per_commit(settings, sent, monkeypatch):
    out, _ = sent
    bind = get_engine(settings)
    # Een update is info (2): standaard (3) niet gestuurd, dat meldt ClusterForge
    cfg = ntfy_media.Config("http://n", "tk", "media", 2, "")
    settings.commit = "aaaa"
    assert not await ntfy_media.announce_update(settings, cfg, bind)  # eerste keer: stil
    settings.commit = "bbbbbbbbbbbbbbbb"
    assert await ntfy_media.announce_update(settings, cfg, bind)
    assert not await ntfy_media.announce_update(settings, cfg, bind)
    assert "bbbbbbbbbbbb" in out[-1][1].body


async def test_haak_en_beheerblok(client, admin, settings, sent, monkeypatch):
    out, _ = sent
    headers, tokens = admin
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    try:
        st = (await client.get(API, headers=headers)).json()
        assert st["on"] is False and st["has_token"] is False and "token" not in st
        assert (await client.post(f"{API}/test", headers=headers)).json() == {
            "ok": False,
            "detail": "no_config",
        }
        async with maker(settings)() as s:
            await plugins.store(
                s,
                "ntfy-media",
                options={
                    "url": "http://ntfy.test",
                    "token": "geheim",
                    "platform_url": "https://m.test",
                },
            )
        st = (await client.get(API, headers=headers)).json()
        assert st["on"] and st["source"] == "plugin" and "geheim" not in str(st)
        assert (await client.post(f"{API}/test", headers=headers)).json()["ok"] is True
        # Een melding via de kern komt via de haak aan
        async with maker(settings)() as s:
            await notify.add(
                s,
                [uuid.UUID(tokens["user"]["id"])],
                "disk",
                {"node": "n1", "percent": 93},
                "/beheer/opslag",
            )
        await notify.drain()
        assert out[-1][1].title == "Media: datadisk bijna vol"
        assert out[-1][0].base == "https://m.test"
    finally:
        await r.stop()
        del app.state.plugins


def test_camera_onbereikbaar():
    """Bugfixronde 8/12 punt 11: een camera of de opnemer die weg is, naar de centrale ntfy."""
    down = {"camera": "Voordeur", "id": "voordeur", "since": "2026-12-08T07:02:00+01:00"}
    m = ntfy_media.message_of("camera_offline", {**down, "reason": "ffmpeg: 401"}, "/camera?c=x")
    assert m and m.title == "Media: camera Voordeur onbereikbaar" and m.priority == 4
    assert "sinds 08/12 07:02 (ffmpeg: 401)" in m.body and m.key == "camera:voordeur"
    assert not ntfy_media.resolves("camera_offline", down)
    back = {**down, "state": "resolved"}
    r = ntfy_media.message_of("camera_offline", back, None)
    assert r and r.priority == 3 and r.key == "camera:voordeur" and r.link == "/camera"
    assert ntfy_media.resolves("camera_offline", back)
    rec = ntfy_media.message_of("camera_offline", {"recorder": True, "since": ""}, None)
    assert (
        rec and rec.title == "Media: de camera-opnemer onbereikbaar" and rec.key == "camera:opnemer"
    )


async def test_probleem_id_in_het_bericht(monkeypatch):
    """post() stuurt de sleutel als sequence_id mee (centraal meldingsysteem 8/12)."""

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"id": "x"})

    real = httpx.AsyncClient

    def client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", client)
    cfg = ntfy_media.Config("http://n", "tk", "media", 3, "")
    msg = ntfy_media.message_of("backup", {"state": "failed"}, None)
    assert msg and (await ntfy_media.post(cfg, msg))[0]
    assert seen[-1]["sequence_id"] == "media-backup" and seen[-1]["priority"] == 4
    assert (await ntfy_media.post(cfg, ntfy_media.test_message()))[0]
    assert "sequence_id" not in seen[-1]


async def test_taal_van_de_installatie(settings, monkeypatch):
    """Webcheck 14/12 ronde 2: de berichten in de standaardtaal van de installatie."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models import Setting

    eng = get_engine(settings)
    assert await ntfy_media.refresh_lang(eng) == "nl"
    assert ntfy_media.message_of("virus", {"virus": "Eicar"}, None).title == "Media: virus gevonden"
    async with AsyncSession(eng) as s:
        s.add(Setting(key="branding", value={"locale": "en"}))
        await s.commit()
    try:
        assert await ntfy_media.refresh_lang(eng) == "en"
        msg = ntfy_media.message_of("virus", {"virus": "Eicar"}, None)
        assert msg.title == "Media: virus found" and "Eicar" in msg.body
        weer = {"state": "open", "id": "weer:x", "title": "Code oranje", "title_en": "Code orange"}
        assert ntfy_media.message_of("weer", weer, None).title == "Code orange"
    finally:
        ntfy_media._LANG[0] = "nl"
