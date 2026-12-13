"""Beschadigde bestanden (bugfixronde 1 van 8/12, app/media/integrity.py): een leesfout EIO is
Code.DAMAGED (ook uit de regels van ffmpeg), de analyse probeert zo'n bestand niet steeds
opnieuw, de ronde meldt het één keer (en "opgelost"), herstel haalt een nieuwe kopie via Film/serie
downloaden (de grab op failed zonder zwarte lijst, het seizoen opnieuw gezocht, het oude bestand
naar de prullenbak), te veel tegelijk zet automatisch herstel op pauze, Controleren leest een
hele bibliotheek, na een import komt er een controle, en Mislukte opnieuw laat een beschadigd
bestand staan."""

from __future__ import annotations

import errno
import hashlib
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app import jobs, notify_text, ntfy_media
from app.arr import engine
from app.media import admin as media_admin
from app.media import analysis, client, importer, integrity
from app.media.client import WorkerFailed
from app.media.types import Probe
from app.media.wire import Code, Op
from app.media.worker import server as worker_server
from app.models import (
    ArrGrab,
    ArrWanted,
    Blob,
    Job,
    MediaItem,
    MediaProbe,
    MediaShow,
    Node,
    Notification,
)
from app.storage import BlobStore
from tests.test_files import mkdir, root
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_scanner import items, library, scan, upload
from tests.test_media_scanner import world as world  # noqa: F401
from tests.test_media_sessions import maker

pytestmark = pytest.mark.anyio

BASE = "/api/v1/admin/media"
READY = {
    "state": "ready",
    "container": "matroska",
    "duration_ms": 6000,
    "streams": [{"index": 0, "type": "video", "codec": "h264", "width": 320, "height": 240}],
}


# --- lezen en de worker --------------------------------------------------------------------


def test_lezen_geeft_ok_mismatch_gone_of_damaged(tmp_path, monkeypatch):
    data = b"inhoud van een film " * 50_000
    sha = hashlib.sha256(data).hexdigest()
    path = tmp_path / sha
    path.write_bytes(data)
    assert integrity.read_check(path, sha) == "ok"
    assert integrity.read_check(path, "0" * 64) == "mismatch"
    assert integrity.read_check(tmp_path / "weg", sha) == "gone"

    def eio(fd, n, offset):
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    monkeypatch.setattr(integrity.os, "pread", eio)
    assert integrity.read_check(path, sha) == "damaged"

    def mount_weg(fd, n, offset):
        raise OSError(errno.ENOTCONN, os.strerror(errno.ENOTCONN))

    # De mount even weg is geen schade: de taak faalt en probeert het later opnieuw
    monkeypatch.setattr(integrity.os, "pread", mount_weg)
    with pytest.raises(OSError):
        integrity.read_check(path, sha)


async def test_de_worker_maakt_van_eio_damaged(tmp_path):
    worker = worker_server.Worker.__new__(worker_server.Worker)
    ctx = SimpleNamespace(
        op=Op.KEYFRAMES, args=SimpleNamespace(fallback=False), children=[], inputs=[]
    )

    async def ffmpeg(ctx):
        raise worker_server.OpError(
            Code.UNREADABLE, "[matroska @ 0x1] Read error at pos. 1234: Input/output error"
        )

    async def python(ctx):
        raise OSError(errno.EIO, os.strerror(errno.EIO))

    async def stuk(ctx):
        raise worker_server.OpError(Code.UNREADABLE, "moov atom not found")

    assert (await worker._execute(ctx, ffmpeg))["code"] == "damaged"
    assert (await worker._execute(ctx, python))["code"] == "damaged"
    assert (await worker._execute(ctx, stuk))["code"] == "unreadable"

    # Testronde 13/12 (CI, fuzz): een demuxer meldt "Input/output error" voor een kapot bestand
    # dat gewoon leest. Na nalezen van de invoer: unreadable, niet damaged.
    kapot = tmp_path / "kapot.mp4"
    kapot.write_bytes(b"\x00" * 100_000)
    fd = os.open(kapot, os.O_RDONLY)
    try:
        ctx.inputs = [fd]
        assert (await worker._execute(ctx, ffmpeg))["code"] == "unreadable"
    finally:
        os.close(fd)


@pytest.fixture
async def blob(settings):
    data = b"geen echte video"
    digest = hashlib.sha256(data).hexdigest()
    path = BlobStore(settings.blob_dir).path(digest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    async with maker(settings)() as session:
        session.add(Blob(sha256=digest, size=len(data), ref_count=1))
        await session.commit()
    return digest


async def test_een_leesfout_verder_in_de_analyse_markeert_het_bestand(settings, blob, monkeypatch):
    async def probe(source, *, limit_s=client.PROBE_TIMEOUT):
        return Probe.model_validate(READY)

    calls: list[str] = []

    async def keyframes(ctx):
        calls.append(ctx.sha)
        raise WorkerFailed(Code.DAMAGED.value, "Input/output error")

    monkeypatch.setattr(client, "probe", probe)
    nep = analysis.Step("nep", 10, lambda p, kind: True, keyframes)
    monkeypatch.setattr(analysis, "_steps", {"probe": analysis._steps["probe"], "nep": nep})
    await analysis.run(settings, {"sha": blob, "library_id": None})
    async with maker(settings)() as session:
        row = await session.get(MediaProbe, blob)
        assert (row.state, row.error) == ("failed", "damaged")
        assert row.streams  # wat er al stond, blijft
    # De volgende analyse doet niets meer (vroeger: drie pogingen per scan, ~700 mislukte taken)
    await analysis.run(settings, {"sha": blob, "library_id": None})
    assert calls == [blob]


# --- de ronde en het herstel -----------------------------------------------------------------


async def show_world(client, headers, settings):
    """Een serie met twee afleveringen van seizoen 1, gevolgd in Film/serie downloaden, met een
    geïmporteerd seizoenspakket (en een seizoen 2 dat er niets mee te maken heeft)."""
    library_id, folder = await library(client, headers, "Series", "shows")
    serie = await mkdir(client, headers, folder, "The Bear (2022)")
    s1 = await mkdir(client, headers, serie, "Season 1")
    await upload(client, headers, s1, "The Bear S01E01.mkv")
    await upload(client, headers, s1, "The Bear S01E02.mkv")
    await scan(settings)
    found = await items(settings, library_id)
    async with maker(settings)() as session:
        show = await session.scalar(select(MediaShow))
        show.ids = {"tmdb": "136315"}
        wanted = ArrWanted(
            kind="show",
            tmdb_id=136315,
            title="The Bear",
            library_id=uuid.UUID(library_id),
            profile="hd-1080p",
            seasons=[1, 2],
            monitored=True,
            searched_at=datetime.now(UTC),
        )
        session.add(wanted)
        await session.flush()
        grabs = {}
        for season, guid in ((1, "pak-s1"), (2, "pak-s2")):
            grab = ArrGrab(
                wanted_id=wanted.id,
                season=season,
                episode=None,
                release=f"The.Bear.S0{season}.1080p.WEB-DL.x264-PAK",
                indexer="Site",
                guid=guid,
                quality="WEBDL-1080p",
                state="imported",
            )
            session.add(grab)
            grabs[season] = grab
        await session.commit()
        nodes = {name: await session.get(Node, item.node_id) for name, item in found.items()}
    return {
        "library_id": library_id,
        "items": found,
        "wanted": wanted.id,
        "grabs": {s: g.id for s, g in grabs.items()},
        "sha": {name: node.blob_id for name, node in nodes.items()},
        "node": {name: node.id for name, node in nodes.items()},
    }


async def mark(settings, *shas: str) -> None:
    async with maker(settings)() as session:
        for sha in shas:
            await integrity.mark(session, sha)
        await session.commit()


async def notices(settings) -> list[Notification]:
    async with maker(settings)() as session:
        return list(
            await session.scalars(
                select(Notification)
                .where(Notification.kind == "media_damaged")
                .order_by(Notification.at)
            )
        )


async def repair_jobs(settings) -> list[Job]:
    async with maker(settings)() as session:
        return list(
            await session.scalars(
                select(Job).where(Job.type == integrity.REPAIR_JOB, Job.status.in_(jobs.ACTIVE))
            )
        )


async def test_melden_en_vanzelf_opnieuw_downloaden(world, client, monkeypatch):
    settings, _, headers = world
    w = await show_world(client, headers, settings)
    sha = w["sha"]["The Bear S01E01.mkv"]
    await mark(settings, sha)

    await integrity.tick(settings)
    [notice] = await notices(settings)
    assert notice.params["state"] == "open" and notice.params["auto"] == "started"
    assert notice.params["count"] == "1" or notice.params["count"] == 1
    assert notice.params["names"] == "The Bear S01E01"
    assert notice.link == "/beheer/media#beschadigd"
    nl = notify_text.text("media_damaged", notice.params, "nl")[1]
    assert nl == (
        "Beschadigde bestanden in media: 1 (nieuw: The Bear S01E01); opnieuw downloaden is gestart"
    )
    # Eerst CONFIRM_AFTER wachten (een hapering van de opslag gaat zo vanzelf over)
    [job] = await repair_jobs(settings)
    run_after = job.run_after if job.run_after.tzinfo else job.run_after.replace(tzinfo=UTC)
    assert run_after > datetime.now(UTC) + timedelta(minutes=9)
    # Nog een ronde: niets nieuws, geen tweede melding
    await integrity.tick(settings)
    assert len(await notices(settings)) == 1

    # Het herstel: opnieuw lezen faalt nog steeds
    monkeypatch.setattr(integrity, "read_check", lambda path, sha: "damaged")
    await integrity.run_repair(settings, {"sha": sha, "manual": False})
    async with maker(settings)() as session:
        pak1 = await session.get(ArrGrab, w["grabs"][1])
        pak2 = await session.get(ArrGrab, w["grabs"][2])
        assert (pak1.state, pak1.reason) == ("failed", integrity.REPAIRED)
        assert pak2.state == "imported"  # een ander seizoen: blijft
        wanted = await session.get(ArrWanted, w["wanted"])
        assert wanted.searched_at is None and wanted.monitored
        # De release van het pakket staat niet op de zwarte lijst: aan de release lag het niet
        assert "pak-s1" not in await engine._blocked(session, wanted)
        item = await session.get(MediaItem, w["items"]["The Bear S01E01.mkv"].node_id)
        assert item.present is False
        node = await session.get(Node, w["node"]["The Bear S01E01.mkv"])
        assert node.deleted_at is not None  # naar de prullenbak, niet weg
        other = await session.get(Node, w["node"]["The Bear S01E02.mkv"])
        assert other.deleted_at is None
        # Zo ziet de zoekronde het: aflevering 1 ontbreekt, het pakket telt niet meer
        assert (1, 1) not in await engine.have_episodes(session, wanted)
        assert (1, 2) in await engine.have_episodes(session, wanted)
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert view["files"] == [] and view["total"] == 0
    assert view["repairs"][0]["result"] == "searching"
    assert view["repairs"][0]["name"] == "The Bear S01E01"

    # De volgende ronde: niets meer beschadigd, dus "opgelost"
    await integrity.tick(settings)
    found = await notices(settings)
    assert [n.params["state"] for n in found] == ["open", "resolved"]
    assert notify_text.text("media_damaged", found[1].params, "nl")[1] == (
        "Geen beschadigde bestanden meer in media"
    )


async def test_toch_weer_leesbaar_haalt_alleen_de_markering_weg(world, client):
    settings, _, headers = world
    w = await show_world(client, headers, settings)
    sha = w["sha"]["The Bear S01E02.mkv"]
    await mark(settings, sha)
    await integrity.run_repair(settings, {"sha": sha, "manual": True})  # leest echt: in orde
    async with maker(settings)() as session:
        assert await session.get(MediaProbe, sha) is None  # de analyse begint opnieuw
        assert (await session.get(ArrGrab, w["grabs"][1])).state == "imported"
        node = await session.get(Node, w["node"]["The Bear S01E02.mkv"])
        assert node.deleted_at is None
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert view["repairs"][0]["result"] == "readable"


async def test_zonder_tmdb_id_met_de_hand(world, client, monkeypatch):
    settings, _, headers = world
    library_id, folder = await library(client, headers, "Films", "movies")
    await upload(client, headers, folder, "Onbekend (2001).mkv")
    await scan(settings)
    item = (await items(settings, library_id))["Onbekend (2001).mkv"]
    async with maker(settings)() as session:
        sha = (await session.get(Node, item.node_id)).blob_id
    await mark(settings, sha)
    monkeypatch.setattr(integrity, "read_check", lambda path, sha: "damaged")
    await integrity.run_repair(settings, {"sha": sha, "manual": True})
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert [f["name"] for f in view["files"]] == ["Onbekend (2001).mkv"]  # blijft in de lijst
    assert view["files"][0]["library"] == "Films"
    assert (view["repairs"][0]["result"], view["repairs"][0]["reason"]) == ("manual", "no_tmdb")


async def test_te_veel_tegelijk_zet_herstel_op_pauze(world, client, monkeypatch):
    settings, _, headers = world
    w = await show_world(client, headers, settings)
    monkeypatch.setattr(integrity, "AUTO_MAX", 1)
    await mark(settings, *w["sha"].values())
    await integrity.tick(settings)
    [notice] = await notices(settings)
    assert notice.params["auto"] == "paused" and notice.params["new"] in (2, "2")
    assert (
        "automatisch herstel staat op pauze"
        in notify_text.text("media_damaged", notice.params, "nl")[1]
    )
    assert await repair_jobs(settings) == []
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert view["paused"] is True and view["total"] == 2
    assert {f["label"] for f in view["files"]} == {"The Bear S01E01", "The Bear S01E02"}

    # Alles herstellen (de knop): beide in de rij, de pauze weg
    r = await client.post(f"{BASE}/damaged/repair", json={}, headers=headers)
    assert r.status_code == 200 and r.json() == {"queued": 2}
    assert len(await repair_jobs(settings)) == 2
    r = await client.post(f"{BASE}/damaged/repair", json={}, headers=headers)
    assert r.json() == {"queued": 0}  # staat al in de rij
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert view["paused"] is False and all(f["repairing"] for f in view["files"])

    # Een ongeldige inhoud (geen sha256): 422
    r = await client.post(f"{BASE}/damaged/repair", json={"shas": ["nietgeldig"]}, headers=headers)
    assert r.status_code == 422


async def test_automatisch_herstellen_uit(world, client):
    settings, _, headers = world
    w = await show_world(client, headers, settings)
    r = await client.put(f"{BASE}/damaged/auto", json={"auto": False}, headers=headers)
    assert r.status_code == 200 and r.json()["auto"] is False
    await mark(settings, w["sha"]["The Bear S01E01.mkv"])
    await integrity.tick(settings)
    [notice] = await notices(settings)
    assert notice.params["auto"] == "off"
    assert await repair_jobs(settings) == []
    nl = notify_text.text("media_damaged", notice.params, "nl")[1]
    assert nl == "Beschadigde bestanden in media: 1 (nieuw: The Bear S01E01)"


async def test_controleren_leest_de_hele_bibliotheek(world, client, monkeypatch):
    settings, _, headers = world
    w = await show_world(client, headers, settings)
    bad = w["sha"]["The Bear S01E01.mkv"]
    real = integrity.read_check
    monkeypatch.setattr(
        integrity, "read_check", lambda path, sha: "damaged" if sha == bad else real(path, sha)
    )
    r = await client.post(f"{BASE}/libraries/{w['library_id']}/check", headers=headers)
    assert r.status_code == 202 and r.json() == {"queued": 2}
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert view["checking"] == 2
    assert await jobs.run_pending(settings, lane="import") == 2
    async with maker(settings)() as session:
        assert (await session.get(MediaProbe, bad)).error == "damaged"
        good = await session.get(MediaProbe, w["sha"]["The Bear S01E02.mkv"])
        assert good is None or good.error != "damaged"
    view = (await client.get(f"{BASE}/damaged", headers=headers)).json()
    assert [f["label"] for f in view["files"]] == ["The Bear S01E01"] and view["checking"] == 0
    # Weer leesbaar (de opslag is terug): een nieuwe controle haalt de markering weg
    monkeypatch.setattr(integrity, "read_check", real)
    async with maker(settings)() as session:
        await integrity.check_later(session, bad, timedelta(0), "test")
        await session.commit()
    await jobs.run_pending(settings, lane="import")
    async with maker(settings)() as session:
        assert await session.get(MediaProbe, bad) is None
    r = await client.post(f"{BASE}/libraries/{uuid.uuid4()}/check", headers=headers)
    assert r.status_code == 404


async def test_mislukte_opnieuw_laat_een_beschadigd_bestand_staan(world, client):
    settings, _, headers = world
    w = await show_world(client, headers, settings)
    bad, other = w["sha"]["The Bear S01E01.mkv"], w["sha"]["The Bear S01E02.mkv"]
    await mark(settings, bad)
    async with maker(settings)() as session:
        row = await session.get(MediaProbe, other)
        if row is None:
            session.add(
                MediaProbe(
                    blob_sha=other, version=analysis.PROBE_VERSION, state="failed", error="x"
                )
            )
        else:
            row.state, row.error = "failed", "unreadable"
        await session.commit()
    async with maker(settings)() as session:
        await media_admin.retry_failed(session, settings)
    async with maker(settings)() as session:
        assert (await session.get(MediaProbe, bad)).error == "damaged"
        assert await session.get(MediaProbe, other) is None


async def test_na_een_import_komt_er_een_controle(media_app, client, admin):  # noqa: F811
    settings, _ = media_app
    headers, tokens = admin
    target = await mkdir(client, headers, (await root(client, headers))["folder"]["id"], "Films")
    src = importer.import_root(settings) / "Bron"
    src.mkdir(parents=True)
    old = time.time() - 3600
    for name, data in (("Film (2001).mkv", b"film" * 100), ("info.txt", b"tekst")):
        (src / name).write_bytes(data)
        os.utime(src / name, (old, old))
    await importer.start("Bron", uuid.UUID(target), uuid.UUID(tokens["user"]["id"]), move=False)
    await jobs.run_pending(settings, lane="import")
    async with maker(settings)() as session:
        checks = list(await session.scalars(select(Job).where(Job.type == integrity.CHECK_JOB)))
    film = hashlib.sha256(b"film" * 100).hexdigest()
    assert [c.payload for c in checks] == [{"sha": film, "why": "import"}]
    run_after = checks[0].run_after
    run_after = run_after if run_after.tzinfo else run_after.replace(tzinfo=UTC)
    assert run_after > datetime.now(UTC) + timedelta(minutes=50)


def test_ntfy_zonder_namen():
    params = {"state": "open", "count": 30, "new": 30, "names": "The Bear S01E01 …"}
    message = ntfy_media.message_of("media_damaged", {**params, "auto": "paused"}, None)
    assert message is not None and message.priority == 4
    assert "The Bear" not in message.title + message.body
    assert "30 bestand(en)" in message.body and "pauze" in message.body
    resolved = ntfy_media.message_of("media_damaged", {"state": "resolved"}, None)
    assert resolved is not None and resolved.key == message.key == "beschadigd"
    assert ntfy_media.resolves("media_damaged", {"state": "resolved"})
    assert not ntfy_media.resolves("media_damaged", params)
    en = notify_text.text("media_damaged", {**params, "auto": "started"}, "en")[1]
    assert en == "Damaged files in media: 30 (new: The Bear S01E01 …); downloading them again"
