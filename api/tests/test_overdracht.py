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
    assert p.builtin and p.default_on and p.migrations == ("0048", "0063")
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


# --- 13-12: aanvullingen tegenover Gokapi en transfer.sh ------------------------------------


async def test_link_per_ontvanger_telt_apart(client, admin, settings, rt):
    headers, _ = admin
    body = {"title": "Voor twee", "max_downloads": 3, "delete_files": False}
    t = (await client.post(API, json=body, headers=headers)).json()
    await upload(client, headers, f"{API}/{t['id']}/tus", "a.txt", b"aaa")
    r = await client.post(
        f"{API}/{t['id']}/links", json={"label": "Piet", "max_downloads": 1}, headers=headers
    )
    assert r.status_code == 201, r.text
    link = r.json()["links"][0]
    assert link["label"] == "Piet" and link["url"].startswith("/o/") and link["url"] != t["url"]
    opened = (await client.post(f"{PUB}/open", json={"token": link["url"][3:]})).json()
    assert opened["info"]["recipient"] == "Piet" and opened["info"]["downloads_left"] == 1
    file_id = opened["info"]["files"][0]["id"]
    key = opened["key"]
    assert (await client.get(f"{PUB}/bestand/{file_id}", params={"key": key})).status_code == 200
    # De link van Piet is op; de gewone link heeft er nog 2
    r = await client.get(f"{PUB}/bestand/{file_id}", params={"key": key})
    assert r.status_code == 410 and r.json()["detail"]["code"] == "transfer_used_up"
    other = (await client.post(f"{PUB}/open", json={"token": t["url"][3:]})).json()
    assert other["info"]["downloads_left"] == 2
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert detail["links"][0]["downloads"] == 1 and detail["downloads"] == 1
    downloads = [e for e in detail["log"] if e["event"] == "download"]
    assert downloads[0]["link"] == "Piet" and downloads[0]["via"] == "web"
    # Weghalen: de link werkt niet meer
    url = f"{API}/{t['id']}/links/{link['id']}"
    assert (await client.delete(url, headers=headers)).status_code == 204
    r = await client.post(f"{PUB}/open", json={"token": link["url"][3:]})
    assert r.status_code == 404


async def test_ip_beschikbaar_vanaf_en_bandbreedte(client, admin, settings, rt):
    headers, _ = admin
    later = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    body = {"title": "Embargo", "available_from": later, "allowed_ips": "10.0.0.0/8"}
    t = (await client.post(API, json=body, headers=headers)).json()
    assert t["state"] == "waiting" and t["allowed_ips"] == "10.0.0.0/8"
    token = t["url"][3:]
    # De testclient is 127.0.0.1: niet in 10.0.0.0/8
    r = await client.post(f"{PUB}/open", json={"token": token})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "transfer_ip"
    r = await client.patch(
        f"{API}/{t['id']}", json={"allowed_ips": "127.0.0.1, 10.0.0.0/8"}, headers=headers
    )
    assert r.json()["allowed_ips"] == "127.0.0.1/32\n10.0.0.0/8"
    r = await client.post(f"{PUB}/open", json={"token": token})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "transfer_not_yet"
    r = await client.patch(
        f"{API}/{t['id']}", json={"available_from": None, "rate_kbps": 8}, headers=headers
    )
    assert r.json()["state"] == "open" and r.json()["rate_kbps"] == 8
    bad = await client.patch(f"{API}/{t['id']}", json={"allowed_ips": "geen-ip"}, headers=headers)
    assert bad.status_code == 422 and bad.json()["detail"]["code"] == "bad_network"
    await upload(client, headers, f"{API}/{t['id']}/tus", "b.bin", b"b" * 2048)
    opened = (await client.post(f"{PUB}/open", json={"token": token})).json()
    file_id = opened["info"]["files"][0]["id"]
    # 2 KB aan 8 KB/s: de inhoud klopt (de grens zelf vertraagt hooguit een kwart seconde)
    r = await client.get(f"{PUB}/bestand/{file_id}", params={"key": opened["key"]})
    assert r.status_code == 200 and r.content == b"b" * 2048


async def test_e2e_geen_zip_of_directe_link(client, admin, settings, rt):
    headers, _ = admin
    t = (await client.post(API, json={"title": "Geheim", "e2e": True}, headers=headers)).json()
    assert t["e2e"] is True
    await upload(client, headers, f"{API}/{t['id']}/tus", "f1.e2e", b"\x00versleuteld")
    r = await client.patch(f"{API}/{t['id']}", json={"e2e_meta": "QUJD"}, headers=headers)
    assert r.json()["e2e_meta"] == "QUJD"
    token = t["url"][3:]
    opened = (await client.post(f"{PUB}/open", json={"token": token})).json()
    assert opened["info"]["e2e"] is True and opened["info"]["e2e_meta"] == "QUJD"
    file_id = opened["info"]["files"][0]["id"]
    r = await client.get(f"{PUB}/zip", params={"key": opened["key"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "transfer_e2e"
    r = await client.get(f"{PUB}/direct/{token}/{file_id}/f1.e2e")
    assert r.status_code == 403
    r = await client.get(f"{PUB}/bestand/{file_id}", params={"key": opened["key"]})
    assert r.content == b"\x00versleuteld"
    # Een ontvangstlink kan niet e2e
    r = await client.post(API, json={"title": "x", "kind": "receive", "e2e": True}, headers=headers)
    assert r.status_code == 422
    plain = (await client.post(API, json={"title": "Gewoon"}, headers=headers)).json()
    r = await client.patch(f"{API}/{plain['id']}", json={"e2e_meta": "QUJD"}, headers=headers)
    assert r.status_code == 422


async def test_curl_uploaden_en_verwijderen(client, admin, settings, rt):
    headers, _ = admin
    r = await client.post("/api/v1/account/app-passwords", json={"name": "curl"}, headers=headers)
    pw = r.json()
    auth = base64.b64encode(f"{pw['login']}:{pw['password']}".encode()).decode()
    basic = {"Authorization": f"Basic {auth}"}
    assert (await client.put(f"{API}/curl/x.txt", content=b"x")).status_code == 401
    r = await client.put(
        f"{API}/curl/hallo.txt",
        content=b"hallo wereld",
        headers={**basic, "Max-Downloads": "1", "Max-Days": "2"},
    )
    assert r.status_code == 201, r.text
    url = r.text.strip()
    assert "/o/" in url and r.headers["X-Url-Delete"].startswith("http")
    token = url.rsplit("/o/", 1)[1]
    opened = (await client.post(f"{PUB}/open", json={"token": token})).json()
    assert opened["info"]["downloads_left"] == 1
    assert [f["path"] for f in opened["info"]["files"]] == ["hallo.txt"]
    items = (await client.get(API, headers=headers)).json()
    mine = next(x for x in items if x["url"].endswith(token))
    assert mine["expires_at"] is not None and mine["max_downloads"] == 1
    r = await client.put(f"{API}/curl/y.txt", content=b"y", headers={**basic, "Max-Days": "nee"})
    assert r.status_code == 400
    # De verwijder-URL: met een foute sleutel 404, met de goede weg
    delete_url = (await client.put(f"{API}/curl/z.txt", content=b"z", headers=basic)).headers[
        "X-Url-Delete"
    ]
    path = "/" + delete_url.split("/", 3)[3]
    assert (await client.delete(path[:-3] + "abc")).status_code == 404
    assert (await client.delete(path)).status_code == 204
    assert len((await client.get(API, headers=headers)).json()) == 1


async def test_log_ouder_dan_en_herinnering(client, admin, settings, rt):
    headers, _ = admin
    soon = (datetime.now(UTC) + timedelta(hours=10)).isoformat()
    body = {"title": "Bijna weg", "expires_at": soon, "notify": True}
    t = (await client.post(API, json=body, headers=headers)).json()
    token = t["url"][3:]
    await client.post(f"{PUB}/open", json={"token": token})
    async with maker(settings)() as session:
        row = await session.get(Transfer, uuid.UUID(t["id"]))
        row.created_at = datetime.now(UTC) - timedelta(days=5)
        await session.commit()
        assert await task.remind(session) == 1
        assert await task.remind(session) == 0  # eenmalig
    # Log: alleen ouder dan 7 dagen wissen laat het verse openen staan
    assert (
        await client.delete(f"{API}/{t['id']}/log?ouder_dan=7", headers=headers)
    ).status_code == 204
    detail = (await client.get(f"{API}/{t['id']}", headers=headers)).json()
    assert [e["event"] for e in detail["log"]] == ["open"]
    await client.delete(f"{API}/{t['id']}/log", headers=headers)
    assert (await client.get(f"{API}/{t['id']}", headers=headers)).json()["log"] == []
