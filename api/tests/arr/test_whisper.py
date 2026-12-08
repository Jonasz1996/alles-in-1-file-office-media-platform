"""Whisper-ondertitels: de rij, het venster, de kaart delen met de upscaler en "auto"."""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.arr import whisper
from app.models import ArrSubtitle, ArrUpscale, ArrWhisper, Node
from tests.arr.test_subs import fake_os, maker, movie  # noqa: F401

pytestmark = pytest.mark.anyio
BASE = "/api/v1/arr/whisper"
ADMIN = "/api/v1/admin/arr/whisper"
SRT = b"1\n00:00:01,000 --> 00:00:02,500\nHallo daar\n\n"
ON = {"enabled": True, "start": 20, "end": 35, "vram_mb": 3072}


@pytest.fixture
def open_window(monkeypatch):
    class Fixed(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            fixed = dt.datetime(2026, 11, 30, 14, 25)
            return fixed.replace(tzinfo=tz) if tz else fixed

        # De routes van de plugins whisper en upscale worden in de test gekoppeld; FastAPI bouwt
        # hun modellen pas bij het eerste verzoek, als dt.datetime al Fixed is
        @classmethod
        def __get_pydantic_core_schema__(cls, source, handler):
            from pydantic_core import core_schema

            return core_schema.datetime_schema()

    from app.routers import arr_upscale, arr_whisper

    monkeypatch.setattr(arr_whisper.dt, "datetime", Fixed)
    monkeypatch.setattr(arr_upscale.dt, "datetime", Fixed)


@pytest.fixture
def window_600(monkeypatch):
    """Het venster altijd open (600 s over), zonder datetime te vervangen: de test zet zelf
    tijden in de database, en die moeten echt zijn."""
    from app.arr import upscale

    monkeypatch.setattr(upscale, "seconds_left", lambda *_: 600)


async def _token(client, headers) -> dict[str, str]:
    token = (await client.post(f"{ADMIN}/token", headers=headers)).json()["token"]
    assert token.startswith("wsp_")
    return {"Authorization": f"Bearer {token}"}


async def test_queue_and_worker(client, admin, settings, fake_os, open_window):  # noqa: F811
    headers, _ = admin
    node_id = await movie(client, headers, settings)

    r = await client.post(BASE, json={"node_id": str(node_id)}, headers=headers)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["state"] == "queued" and job["language"] == "auto" and job["task"] == "transcribe"
    assert (
        await client.post(BASE, json={"node_id": str(node_id)}, headers=headers)
    ).status_code == 409

    assert (await client.post("/api/v1/whisper/claim")).status_code == 401
    w = await _token(client, headers)
    # Uit: geen werk
    assert (await client.post("/api/v1/whisper/claim", headers=w)).status_code == 204
    r = await client.put(ADMIN, json=ON, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["window_open"] is True and r.json()["model"] == "large-v3-turbo"

    r = await client.post("/api/v1/whisper/claim", headers=w)
    assert r.status_code == 200, r.text
    claim = r.json()
    assert claim["id"] == job["id"] and claim["seconds_left"] == 10 * 60
    assert claim["language"] == "auto" and claim["chunks_done"] == 0
    src = await client.get(f"/api/v1/whisper/jobs/{job['id']}/source", headers=w)
    assert src.status_code == 200 and len(src.content) == 200_000

    r = await client.post(
        f"/api/v1/whisper/jobs/{job['id']}/progress",
        json={"chunks_done": 1, "chunks_total": 30, "detected": "en"},
        headers=w,
    )
    assert r.json() == {"seconds_left": 10 * 60}
    # Hervatten: dezelfde job, met de taal die het eerste stuk liet horen
    again = (await client.post("/api/v1/whisper/claim", headers=w)).json()
    assert again["chunks_done"] == 1 and again["language"] == "en"

    bad = await client.put(
        f"/api/v1/whisper/jobs/{job['id']}/result?lang=en", content=b"geen srt", headers=w
    )
    assert bad.status_code == 422
    r = await client.put(f"/api/v1/whisper/jobs/{job['id']}/result?lang=en", content=SRT, headers=w)
    assert r.status_code == 204, r.text
    [row] = (await client.get(BASE, headers=headers)).json()
    assert row["state"] == "done" and row["detected"] == "en"
    async with maker(settings)() as session:
        video = await session.get(Node, node_id)
        result = await session.get(Node, uuid.UUID(row["result_node_id"]))
        assert result.name == "Inception (2010).en.whisper.srt"
        assert result.parent_id == video.parent_id and result.owner_id == video.owner_id
    # BACKLOG punt 15: wie de taak startte krijgt een melding, met een link naar de map
    [note] = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    assert note["kind"] == "task" and note["link"] == f"/map/{video.parent_id}"
    assert note["params"] == {"task": "whisper", "state": "done", "title": result.name}


async def test_gpu_shared_with_upscaler(client, admin, settings, fake_os, window_600):  # noqa: F811
    """Loopt er een upscale-job (kort geleden gezien), dan krijgt Whisper geen werk; en
    andersom."""
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    await client.post(BASE, json={"node_id": str(node_id)}, headers=headers)
    w = await _token(client, headers)
    await client.put(ADMIN, json=ON, headers=headers)
    async with maker(settings)() as session:
        session.add(ArrUpscale(node_id=node_id, state="running", seen_at=dt.datetime.now(dt.UTC)))
        await session.commit()
    r = await client.post("/api/v1/whisper/claim", headers=w)
    # De reden staat in een kop: de ondertitelaar zet hem in zijn log (bugfixronde 1 van 8/12)
    assert r.status_code == 204 and r.headers["X-Platform-Note"] == "de kaart is van de upscaler"
    # De upscaler viel stil (lang niet gezien): de kaart is weer vrij
    async with maker(settings)() as session:
        row = await session.scalar(select(ArrUpscale))
        row.seen_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=10)
        await session.commit()
    assert (await client.post("/api/v1/whisper/claim", headers=w)).status_code == 200

    # Nu is Whisper bezig: de upscaler krijgt niets
    up = (await client.post("/api/v1/admin/arr/upscale/token", headers=headers)).json()["token"]
    body = {"enabled": True, "start": 20, "end": 40, "vram_mb": 4096}
    await client.put("/api/v1/admin/arr/upscale", json=body, headers=headers)
    r = await client.post("/api/v1/upscaler/claim", headers={"Authorization": f"Bearer {up}"})
    assert r.status_code == 204
    assert r.headers["X-Platform-Note"] == "de kaart is van de ondertitelaar"


async def test_cancel_stops_worker(client, admin, settings, fake_os, open_window):  # noqa: F811
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    job = (await client.post(BASE, json={"node_id": str(node_id)}, headers=headers)).json()
    w = await _token(client, headers)
    await client.put(ADMIN, json=ON, headers=headers)
    assert (await client.post("/api/v1/whisper/claim", headers=w)).status_code == 200
    assert (await client.delete(f"{BASE}/{job['id']}", headers=headers)).status_code == 204
    r = await client.post(
        f"/api/v1/whisper/jobs/{job['id']}/progress", json={"chunks_done": 1}, headers=w
    )
    assert r.status_code == 409
    # Nog eens weghalen: nu echt weg
    assert (await client.delete(f"{BASE}/{job['id']}", headers=headers)).status_code == 204
    assert (await client.get(BASE, headers=headers)).json() == []


async def test_auto_waits_for_opensubtitles(client, admin, settings, fake_os, monkeypatch):  # noqa: F811
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    monkeypatch.setattr(whisper, "STATE", whisper._State())
    await client.put(ADMIN, json={**ON, "auto": True}, headers=headers)
    # OpenSubtitles staat aan en zocht nog niet: niets
    assert await whisper.tick(settings, force=True) == 0
    async with maker(settings)() as session:
        session.add(ArrSubtitle(node_id=node_id, lang="nl", state="none", tries=1))
        await session.commit()
    assert await whisper.tick(settings, force=True) == 1
    async with maker(settings)() as session:
        row = await session.scalar(select(ArrWhisper))
        assert row.node_id == node_id and row.auto and row.state == "queued"
    # Eén keer per video
    assert await whisper.tick(settings, force=True) == 0


async def test_cluster_key_for_gpu_helpers(client, admin, settings, window_600):
    """Bug 3 van 6/12: de sleutel van het cluster (ClusterForge) werkt voor de ondertitelaar en de
    upscaler, naast het token van /beheer; te kort of fout: 401."""
    headers, _ = admin
    await client.put(ADMIN, json=ON, headers=headers)
    key = "k" * 64
    settings.whisper_worker_key = key
    settings.upscale_worker_key = "u" * 64
    ok = await client.post("/api/v1/whisper/claim", headers={"Authorization": f"Bearer {key}"})
    assert ok.status_code in (200, 204), ok.text
    bad = await client.post("/api/v1/whisper/claim", headers={"Authorization": "Bearer fout"})
    assert bad.status_code == 401
    up = await client.post(
        "/api/v1/upscaler/claim", headers={"Authorization": f"Bearer {'u' * 64}"}
    )
    assert up.status_code in (200, 204), up.text
    settings.whisper_worker_key = "kort"
    assert (
        await client.post("/api/v1/whisper/claim", headers={"Authorization": "Bearer kort"})
    ).status_code == 401


async def test_worker_reports_without_job(client, admin, settings, window_600):
    """Bug 4 van 6/12: de ondertitelaar meldt zich bij elke vraag, ook zonder job; een fout
    token is zichtbaar op /beheer."""
    from app.arr import heartbeat

    heartbeat.BEATS.clear()
    headers, _ = admin
    auth = await _token(client, headers)
    view = (await client.get(ADMIN, headers=headers)).json()
    assert view["worker_seen_at"] is None
    assert (await client.post("/api/v1/whisper/claim", headers=auth)).status_code == 204
    view = (await client.get(ADMIN, headers=headers)).json()
    assert view["worker_seen_at"] is not None and view["worker_note"] == "uit"
    await client.put(ADMIN, json=ON, headers=headers)
    assert (await client.post("/api/v1/whisper/claim", headers=auth)).status_code == 204
    assert (await client.get(ADMIN, headers=headers)).json()["worker_note"] == "niets in de rij"
    bad = {"Authorization": "Bearer fout"}
    assert (await client.post("/api/v1/whisper/claim", headers=bad)).status_code == 401
    assert (await client.get(ADMIN, headers=headers)).json()["bad_token_at"] is not None
    heartbeat.BEATS.clear()
