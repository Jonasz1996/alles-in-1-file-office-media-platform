"""Overdracht (plugin overdracht, de Gokapi-vervanger; routers/overdracht.py, app/overdracht.py):
versturen met downloadlimiet, wachtwoord, log, zip en directe link; ontvangen met grenzen;
dichtzetten na afloop; uit = 404."""

from __future__ import annotations

import base64
import io
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import overdracht as task
from app import plugins
from app.main import _hide, app
from app.models import Node, Share, Transfer
from app.plugins import catalog, runtime
from tests.factories import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/overdracht"
PUB = f"{API}/publiek"
TUS = {"Tus-Resumable": "1.0.0"}
PATCH = {**TUS, "Content-Type": "application/offset+octet-stream"}
UA = {"User-Agent": "Testbrowser/1.0"}


def meta(**values: str) -> str:
    return ",".join(f"{k} {base64.b64encode(v.encode()).decode()}" for k, v in values.items())


def bearer(key: str) -> dict:
    return {"Authorization": f"Bearer {key}"}


def test_manifest():
    p = catalog.by_id()["overdracht"]
    assert p.builtin and p.default_on and p.migrations == ("0047",)
    assert p.tasks == ("app.overdracht:loop",)


def test_logs_verbergen_het_token():
    line = '"GET /o/geheimtoken HTTP/1.1" "GET /api/v1/overdracht/publiek/direct/abc/1/x.jpg"'
    hidden = _hide(line)
    assert "geheimtoken" not in hidden and "/abc/" not in hidden


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def upload(client, headers, url, name, data: bytes, **extra):
    r = await client.post(
        url,
        headers={**headers, **TUS, "Upload-Length": str(len(data)),
                 "Upload-Metadata": meta(filename=name, **extra)},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    location = r.headers["Location"]
    if data:
        r = await client.patch(
            location, content=data, headers={**headers, **PATCH, "Upload-Offset": "0"}
        )
        assert r.status_code == 204, r.text
    return location


async def test_versturen_tellen_log_zip(client, admin, settings, rt):
    headers, _ = admin
    settings.max_upload_bytes = 10  # Bestanden: 10 bytes; een overdracht kent geen grens
    body = {"title": "Foto's voor oma", "message": "Veel plezier", "max_downloads": 3,
            "password": "geheim12", "notify": True}  # fmt: skip
    r = await client.post(API, json=body, headers=headers)
    assert r.status_code == 201, r.text
    t = r.json()
    assert t["state"] == "open" and t["has_password"] and t["url"].startswith("/o/")
    assert t["delete_files"] is True
    await upload(client, headers, f"{API}/{t['id']}/tus", "a.txt", b"x" * 100)
    await upload(client, headers, f"{API}/{t['id']}/tus", "b.txt", b"hallo", path="sub/map")
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert sorted(f["path"] for f in detail["files"]) == ["a.txt", "sub/map/b.txt"]
    assert detail["total_bytes"] == 105
    # De map staat in Bestanden onder Overdrachten
    async with maker(settings)() as session:
        folder = await session.get(Node, uuid.UUID(detail["folder_id"]))
        parent = await session.get(Node, folder.parent_id)
        assert parent.name == "Overdrachten" and folder.name.startswith("Foto's voor oma (")

    token = t["url"].removeprefix("/o/")
    r = await client.post(f"{PUB}/open", json={"token": token})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "password_required"
    r = await client.post(f"{PUB}/open", json={"token": token, "password": "fout-fout"}, headers=UA)
    assert r.json()["detail"]["code"] == "wrong_password"
    r = await client.post(f"{PUB}/open", json={"token": token, "password": "geheim12"}, headers=UA)
    assert r.status_code == 200, r.text
    opened = r.json()
    key, info = opened["key"], opened["info"]
    assert info["downloads_left"] == 3 and info["message"] == "Veel plezier"
    files = {f["path"]: f["id"] for f in info["files"]}

    # Eén download; hervatten (Range verder dan 0) en HEAD tellen niet
    r = await client.get(f"{PUB}/bestand/{files['a.txt']}", params={"key": key}, headers=UA)
    assert r.status_code == 200 and r.content == b"x" * 100
    r = await client.get(
        f"{PUB}/bestand/{files['a.txt']}", params={"key": key}, headers={"Range": "bytes=50-"}
    )
    assert r.status_code == 206
    r = await client.head(f"{PUB}/bestand/{files['a.txt']}", params={"key": key})
    assert r.status_code == 200
    assert (await client.get(f"{PUB}/info", headers=bearer(key))).json()["downloads_left"] == 2

    # Zip: alles, telt als één
    r = await client.get(f"{PUB}/zip", params={"key": key})
    assert r.status_code == 200
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "a.txt" in names and "sub/map/b.txt" in names
    r = await client.get(f"{PUB}/bestand/{files['sub/map/b.txt']}", params={"key": key})
    assert r.status_code == 200 and r.content == b"hallo"
    # Op: 410
    r = await client.get(f"{PUB}/bestand/{files['a.txt']}", params={"key": key})
    assert r.status_code == 410 and r.json()["detail"]["code"] == "transfer_used_up"
    r = await client.post(f"{PUB}/open", json={"token": token, "password": "geheim12"})
    assert r.status_code == 410

    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert detail["downloads"] == 3 and detail["state"] == "used_up"
    events = [(e["event"], e["counted"]) for e in detail["log"]]
    assert events.count(("download", True)) == 2 and ("zip", True) in events
    assert ("resume", False) in events and ("password", False) in events
    first = [e for e in detail["log"] if e["event"] == "open"][0]
    assert first["user_agent"] == "Testbrowser/1.0" and first["ip"]
    # Een melding bij elke download
    r = await client.get("/api/v1/notifications", headers=headers)
    assert any(n["kind"] == "transfer" for n in r.json()["items"])

    # Dichtzetten: de map naar de prullenbak
    async with maker(settings)() as session:
        assert await task.close_ended(session) == 1
        folder = await session.get(Node, uuid.UUID(detail["folder_id"]), populate_existing=True)
        assert folder.deleted_at is not None
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert detail["state"] == "ended" and detail["files"] == []

    # Weg, met het log
    assert (await client.delete(f"{API}/{t['id']}", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/{t['id']}", headers=headers)).status_code == 404


async def test_directe_link_en_verlopen(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post(API, json={"title": "Los", "delete_files": False}, headers=headers)
    t = r.json()
    await upload(client, headers, f"{API}/{t['id']}/tus", "foto.txt", b"inhoud")
    token = t["url"].removeprefix("/o/")
    info = (await client.post(f"{PUB}/open", json={"token": token})).json()["info"]
    assert info["downloads_left"] is None
    file_id = info["files"][0]["id"]
    r = await client.get(f"{PUB}/direct/{token}/{file_id}/foto.txt")
    assert r.status_code == 200 and r.content == b"inhoud"
    # Verlopen: dicht, maar de bestanden blijven (delete_files uit)
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    r = await client.patch(f"{API}/{t['id']}", json={"expires_at": past}, headers=headers)
    assert r.json()["state"] in ("expired", "ended")
    assert (await client.get(f"{PUB}/direct/{token}/{file_id}/foto.txt")).status_code == 410
    async with maker(settings)() as session:
        await task.close_ended(session)
        row = await session.scalar(select(Transfer).where(Transfer.id == uuid.UUID(t["id"])))
        assert row.ended_at is not None
        folder = await session.get(Node, row.folder_id)
        assert folder.deleted_at is None
    # Opnieuw openzetten
    r = await client.patch(f"{API}/{t['id']}", json={"expires_at": None}, headers=headers)
    assert r.json()["state"] == "open"
    assert (await client.get(f"{PUB}/direct/{token}/{file_id}/foto.txt")).status_code == 200


async def test_ontvangen_met_grenzen(client, admin, settings, rt):
    headers, _ = admin
    body = {"kind": "receive", "title": "Stuur me je foto's", "max_files": 2, "notify": True}
    t = (await client.post(API, json=body, headers=headers)).json()
    assert t["kind"] == "receive" and t["max_files"] == 2
    token = t["url"].removeprefix("/o/")
    opened = (await client.post(f"{PUB}/open", json={"token": token})).json()
    key = opened["key"]
    assert opened["info"]["files_left"] == 2 and opened["info"]["files"] == []
    # Downloaden kan niet met een ontvangstlink
    assert (await client.get(f"{PUB}/zip", params={"key": key})).status_code == 403
    await upload(client, bearer(key), f"{PUB}/tus", "een.jpg", b"1" * 20)
    await upload(client, bearer(key), f"{PUB}/tus", "twee.jpg", b"2" * 20)
    r = await client.post(
        f"{PUB}/tus",
        headers={**bearer(key), **TUS, "Upload-Length": "5", "Upload-Metadata": meta(filename="d")},
    )
    assert r.status_code == 413 and r.json()["detail"]["code"] == "transfer_full"
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert sorted(f["path"] for f in detail["files"]) == ["een.jpg", "twee.jpg"]
    assert [e["event"] for e in detail["log"]].count("upload") == 2
    # De map staat onder Overdrachten/Ontvangen; de uploadlink erachter is van de plugin
    async with maker(settings)() as session:
        folder = await session.get(Node, uuid.UUID(detail["folder_id"]))
        assert (await session.get(Node, folder.parent_id)).name == "Ontvangen"
        row = await session.get(Transfer, uuid.UUID(t["id"]))
        share = await session.get(Share, row.share_id)
        assert share.permission == "upload" and share.token not in token
    # Verwijderen haalt de uploadlink weg
    assert (await client.delete(f"{API}/{t['id']}", headers=headers)).status_code == 204
    async with maker(settings)() as session:
        assert await session.get(Share, row.share_id) is None


async def test_uit_is_404(client, admin, settings, rt):
    headers, _ = admin
    t = (await client.post(API, json={"title": "Weg"}, headers=headers)).json()
    async with maker(settings)() as session:
        await plugins.store(session, "overdracht", enabled=False)
    await rt.refresh()
    assert (await client.get(API, headers=headers)).status_code == 404
    token = t["url"].removeprefix("/o/")
    assert (await client.post(f"{PUB}/open", json={"token": token})).status_code in (404, 405)
