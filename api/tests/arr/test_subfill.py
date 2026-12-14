"""Ontbrekende Nederlandse ondertitels aanvullen (bugfixronde 1 van 8/12, punt 3): eerst een
bestaande ondertitel vertalen, anders Whisper (en die daarna vertalen); de dekking op Beheer en
de voorkeur per profiel in de speler."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.arr import subfill, whisper
from app.main import app
from app.media.state import MediaState
from app.models import ArrSubtitle, ArrWhisper, Job, MediaItem, MediaProbe, Node
from app.translate import engine
from tests.arr.test_subs import fake_os, maker, movie  # noqa: F401
from tests.arr.test_whisper import ADMIN, BASE, ON, _token, open_window  # noqa: F401
from tests.test_files import put

pytestmark = pytest.mark.anyio

EN_SRT = b"1\n00:00:01,000 --> 00:00:02,000\nHello there\n\n2\n00:00:03,000 --> 00:00:04,000\nBye\n"


class FakeEngine:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, str]] = []

    async def translate(self, texts, source, target, fmt="text"):
        self.calls.append((source, target))
        if self.fail:
            raise engine.EngineError("translate_unreachable")
        return [f"[{target}] {t}" for t in texts], None


@pytest.fixture
def fake_engine(monkeypatch):
    eng = FakeEngine()
    monkeypatch.setattr(engine, "pick", lambda settings, conf: eng)
    monkeypatch.setattr(whisper, "STATE", whisper._State())
    subfill.forget_coverage()
    return eng


async def with_english_sidecar(client, headers, settings, node_id: uuid.UUID) -> uuid.UUID:
    async with maker(settings)() as session:
        video = await session.get(Node, node_id)
        folder = str(video.parent_id)
    r = await put(client, headers, folder, "Inception (2010).en.srt", EN_SRT)
    assert r.status_code == 201, r.text
    sub_id = uuid.UUID(r.json()["id"])
    async with maker(settings)() as session:
        item = await session.get(MediaItem, node_id)
        item.subs = [{"node": str(sub_id), "lang": "eng", "forced": False, "sdh": False}]
        session.add(ArrSubtitle(node_id=node_id, lang="nl", state="none", tries=1))
        await session.commit()
    return sub_id


async def queued_jobs(settings) -> list[Job]:
    async with maker(settings)() as session:
        return list(await session.scalars(select(Job).where(Job.type == subfill.JOB)))


async def test_translates_existing_subtitle(client, admin, settings, fake_os, fake_engine):  # noqa: F811
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    await with_english_sidecar(client, headers, settings, node_id)
    await client.put(ADMIN, json={**ON, "auto": True}, headers=headers)

    assert await whisper.tick(settings, force=True) == 1
    [job] = await queued_jobs(settings)
    assert job.payload["source"]["kind"] == "file" and job.payload["source"]["lang"] == "en"
    async with maker(settings)() as session:
        assert await session.scalar(select(ArrWhisper)) is None  # geen grafische kaart nodig

    await subfill.run_translate(settings, job.payload)
    assert fake_engine.calls == [("en", "nl")]
    async with maker(settings)() as session:
        row = await session.get(ArrSubtitle, (node_id, "nl"))
        assert row.state == "found" and row.release == "vertaald uit en"
        sub = await session.get(Node, row.sub_node_id)
        assert sub.name == "Inception (2010).nl.vertaald.srt"
        video = await session.get(Node, node_id)
        assert sub.parent_id == video.parent_id and sub.owner_id == video.owner_id
        from app.storage import BlobStore

        text = BlobStore(settings.blob_dir).path(sub.blob_id).read_text()
    assert "00:00:01,000 --> 00:00:02,000\n[nl] Hello there" in text
    # Gevonden: de volgende ronde niets meer
    whisper.STATE.offset = 0
    assert await whisper.tick(settings, force=True) == 0


async def test_whisper_when_nothing_to_translate(client, admin, settings, fake_os, fake_engine):  # noqa: F811
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    async with maker(settings)() as session:
        session.add(ArrSubtitle(node_id=node_id, lang="nl", state="none", tries=1))
        await session.commit()
    await client.put(ADMIN, json={**ON, "auto": True}, headers=headers)
    assert await whisper.tick(settings, force=True) == 1
    async with maker(settings)() as session:
        row = await session.scalar(select(ArrWhisper))
        assert row.node_id == node_id and row.auto and row.task == "transcribe"
    assert await queued_jobs(settings) == []


async def test_dutch_audio_needs_no_subtitle(client, admin, settings, fake_os, fake_engine):  # noqa: F811
    headers, _ = admin
    streams = [{"index": 1, "type": "audio", "lang": "dut", "default": True}]
    node_id = await movie(client, headers, settings, streams=streams)
    async with maker(settings)() as session:
        session.add(ArrSubtitle(node_id=node_id, lang="nl", state="none", tries=1))
        await session.commit()
    await client.put(ADMIN, json={**ON, "auto": True}, headers=headers)
    assert await whisper.tick(settings, force=True) == 0


async def test_failed_translation_falls_back_to_whisper(
    client,
    admin,
    settings,
    fake_os,  # noqa: F811
    fake_engine,
):
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    await with_english_sidecar(client, headers, settings, node_id)
    await client.put(ADMIN, json={**ON, "auto": True}, headers=headers)
    assert await whisper.tick(settings, force=True) == 1
    [job] = await queued_jobs(settings)
    fake_engine.fail = True
    await subfill.run_translate(settings, job.payload)
    async with maker(settings)() as session:
        row = await session.scalar(select(ArrWhisper))
        assert row is not None and row.node_id == node_id and row.state == "queued"
        assert await session.get(ArrSubtitle, (node_id, "nl")) is not None  # nog "none"


async def test_whisper_result_is_translated(
    client,
    admin,
    settings,
    fake_os,  # noqa: F811
    fake_engine,
    open_window,  # noqa: F811
):
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    job = (await client.post(BASE, json={"node_id": str(node_id)}, headers=headers)).json()
    w = await _token(client, headers)
    await client.put(ADMIN, json=ON, headers=headers)
    assert (await client.post("/api/v1/whisper/claim", headers=w)).status_code == 200
    r = await client.put(
        f"/api/v1/whisper/jobs/{job['id']}/result?lang=en", content=EN_SRT, headers=w
    )
    assert r.status_code == 204, r.text
    [queued] = await queued_jobs(settings)
    assert queued.payload["source"]["kind"] == "whisper"
    await subfill.run_translate(settings, queued.payload)
    async with maker(settings)() as session:
        row = await session.get(ArrWhisper, uuid.UUID(job["id"]))
        result = await session.get(Node, row.result_node_id)
        assert result.name == "Inception (2010).nl.whisper.srt"
        names = set(
            await session.scalars(select(Node.name).where(Node.parent_id == result.parent_id))
        )
    # De ondertitel in de gesproken taal blijft ernaast
    assert "Inception (2010).en.whisper.srt" in names


async def test_coverage_view(client, admin, settings, fake_os, fake_engine):  # noqa: F811
    headers, _ = admin
    node_id = await movie(client, headers, settings)
    async with maker(settings)() as session:
        video = await session.get(Node, node_id)
        item = await session.get(MediaItem, node_id)
        folder, library = str(video.parent_id), item.library_id
    for name, subs_, audio in (
        ("Met NL.mkv", [{"node": str(uuid.uuid4()), "lang": "nld", "forced": False}], "eng"),
        ("Nederlands gesproken.mkv", [], "dut"),
    ):
        r = await put(client, headers, folder, name, name.encode() * 100)
        nid = uuid.UUID(r.json()["id"])
        async with maker(settings)() as session:
            node = await session.get(Node, nid)
            session.add(
                MediaItem(
                    node_id=nid,
                    library_id=library,
                    kind="movie",
                    title=name[:-4],
                    sort_title=name.lower(),
                    subs=subs_,
                )
            )
            session.add(
                MediaProbe(
                    blob_sha=node.blob_id,
                    version=1,
                    state="ready",
                    streams=[{"index": 1, "type": "audio", "lang": audio, "default": True}],
                )
            )
            await session.commit()
    r = await client.get("/api/v1/admin/arr/subtitles?fresh=true", headers=headers)
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["target"] == "nl" and view["languages"] == ["nl", "en"]
    assert (view["total"], view["with_lang"], view["native"], view["missing"]) == (3, 1, 1, 1)
    [missing] = view["sample"]
    assert missing["label"] == "Inception" and missing["search"] is None
    assert [s["name"] for s in view["sources"]] == ["opensubtitles"]
    assert view["translate"] is True
    r = await client.post("/api/v1/admin/arr/subtitles/search", headers=headers)
    assert r.status_code == 202


async def test_subtitle_pref_per_profile(client, admin, settings, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(app.state, "media", MediaState(enabled=True), raising=False)
    url = "/api/v1/media/prefs"
    assert (await client.get(url, headers=headers)).json() == {
        "profile": "self",
        "subtitles": "nl",
    }
    r = await client.put(url, json={"subtitles": "off"}, headers=headers)
    assert r.status_code == 200 and r.json()["subtitles"] == "off"
    assert (
        await client.put(url, json={"subtitles": "Nederlands"}, headers=headers)
    ).status_code == 422
    kids = (
        await client.post("/api/v1/media/profiles", json={"name": "Kinderen"}, headers=headers)
    ).json()
    token = (
        await client.post(f"/api/v1/media/profiles/{kids['id']}/select", json={}, headers=headers)
    ).json()["token"]
    as_kids = {**headers, "X-Media-Profile": token}
    # Elk profiel zijn eigen voorkeur
    assert (await client.get(url, headers=as_kids)).json()["subtitles"] == "nl"
    await client.put(url, json={"subtitles": "en"}, headers=as_kids)
    assert (await client.get(url, headers=as_kids)).json()["subtitles"] == "en"
    assert (await client.get(url, headers=headers)).json()["subtitles"] == "off"
    # Profiel weg: zijn voorkeur ook
    assert (
        await client.delete(f"/api/v1/media/profiles/{kids['id']}", headers=headers)
    ).status_code == 204
    from app.models import Setting

    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    async with maker(settings)() as session:
        row = await session.get(Setting, f"media_prefs:{me['id']}")
        assert set(row.value) == {"_"}
