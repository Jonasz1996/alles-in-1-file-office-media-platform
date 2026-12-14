"""Client-apps 0.2: de versie per app (label van de asset in de release `clients`) en de
update-check van de desktop-app (GET /api/v1/apps/versions, zonder login). Plus de CORS-kop op
/api/v1/stream/ voor de Chromecast-ontvanger."""

import hashlib
import json
import os

import httpx
import pytest

from app import client_fetch


@pytest.mark.anyio
async def test_versies_zonder_login_en_in_de_lijst(client, admin, settings):
    headers, _ = admin
    folder = settings.data_dir / "apps"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "platform-windows.exe").write_bytes(b"MZ")
    (folder / "platform-android.apk").write_bytes(b"PK")
    # linux heeft een versie maar geen bestand: telt niet
    (folder / "versions.json").write_text(
        json.dumps(
            {
                "platform-windows.exe": "0.2.0",
                "platform-android.apk": "0.2.0",
                "platform-linux.deb": "0.2.0",
            }
        )
    )
    r = await client.get("/api/v1/apps/versions")
    assert r.status_code == 200
    got = r.json()
    got.pop("webos", None)  # de webOS-app uit de checkout (eigen test hieronder)
    assert got == {"android": "0.2.0", "windows": "0.2.0"}
    r = await client.get("/api/v1/apps", headers=headers)
    by_id = {a["id"]: a for a in r.json()}
    assert by_id["windows"]["version"] == "0.2.0"
    assert by_id["linux"]["state"] == "later"


@pytest.mark.anyio
async def test_versies_leeg_zonder_bestanden(client, settings, tmp_path, monkeypatch):
    from app.routers import client_apps

    monkeypatch.setattr(client_apps, "_webos_dir", lambda _s: None)
    r = await client.get("/api/v1/apps/versions")
    assert r.status_code == 200
    assert r.json() == {}


@pytest.mark.anyio
async def test_versie_van_de_webos_app(client, settings, tmp_path, monkeypatch):
    """De tv-app vraagt /versions en zegt het als er een nieuwere .ipk is (webOS 1.0.1)."""
    from app.routers import client_apps

    folder = tmp_path / "webos"
    folder.mkdir()
    for name in client_apps.WEBOS_FILES:
        (folder / name).write_bytes(b"x")
    (folder / "appinfo.json").write_text(json.dumps({"id": "org.platform.tv", "version": "1.2.3"}))
    monkeypatch.setattr(client_apps, "_webos_dir", lambda _s: folder)
    r = await client.get("/api/v1/apps/versions")
    assert r.json() == {"webos": "1.2.3"}
    (folder / "appinfo.json").write_text("kapot")
    r = await client.get("/api/v1/apps/versions")
    assert r.status_code == 200 and r.json() == {}


def test_label_wordt_versie():
    assert client_fetch._version("0.2.0") == "0.2.0"
    assert client_fetch._version("v0.2.1") == "0.2.1"
    assert client_fetch._version("") is None
    assert client_fetch._version("<script>") is None
    assert client_fetch._version(None) is None
    assert client_fetch._version("1" * 40) is None


@pytest.mark.anyio
async def test_fetch_bewaart_de_versie(settings, monkeypatch, tmp_path):
    settings.clients_repo = "iemand/repo"
    release = {
        "assets": [
            {
                "name": "platform-windows.exe",
                "label": "0.2.0",
                "size": 2,
                "updated_at": "2026-11-29T20:00:00Z",
                "url": "https://api.github.com/asset/1",
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/tags/clients-stabiel"):
            return httpx.Response(404)  # nog geen stabiele release
        if request.url.path.endswith("/releases/tags/clients"):
            return httpx.Response(200, json=release)
        return httpx.Response(200, content=b"MZ")

    real = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(client_fetch.httpx, "AsyncClient", fake_client)
    assert await client_fetch.fetch(settings) == ["platform-windows.exe"]
    folder = client_fetch.apps_dir(settings)
    assert client_fetch.versions(folder) == {"platform-windows.exe": "0.2.0"}
    # Een tweede ronde zonder nieuw bestand houdt de versie
    assert await client_fetch.fetch(settings) == []
    assert client_fetch.versions(folder) == {"platform-windows.exe": "0.2.0"}


@pytest.mark.anyio
async def test_stream_mag_van_een_andere_origin(client):
    # Ook een fout onder /api/v1/stream/ krijgt de koppen van Keuze 35 en nu ACAO *
    r = await client.get("/api/v1/stream/onbekend.abc/master.m3u8")
    assert r.headers["access-control-allow-origin"] == "*"
    assert r.headers["cross-origin-resource-policy"] == "same-origin"
    r = await client.options(
        "/api/v1/stream/onbekend.abc/0.m4s",
        headers={"Origin": "https://www.gstatic.com", "Access-Control-Request-Method": "GET"},
    )
    assert r.status_code == 204
    assert r.headers["access-control-allow-origin"] == "*"
    assert "Range" in r.headers["access-control-allow-headers"]


@pytest.mark.anyio
async def test_sha256_zonder_login_en_vernieuwd_na_wijziging(client, settings):
    folder = settings.data_dir / "apps"
    folder.mkdir(parents=True, exist_ok=True)
    apk = folder / "platform-android.apk"
    apk.write_bytes(b"PK-eerste")
    r = await client.get("/api/v1/apps/sha256")
    assert r.status_code == 200
    assert r.json() == {"android": hashlib.sha256(b"PK-eerste").hexdigest()}
    # Een nieuwe APK (andere grootte en mtime): een nieuwe som, niet die uit het geheugen
    apk.write_bytes(b"PK-tweede-versie")
    st = apk.stat()
    os.utime(apk, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    r = await client.get("/api/v1/apps/sha256")
    assert r.json() == {"android": hashlib.sha256(b"PK-tweede-versie").hexdigest()}


@pytest.mark.anyio
async def test_fetch_onthoudt_wat_lukte_als_de_ronde_wegvalt(settings, monkeypatch):
    """Cluster: valt een ronde halverwege weg, dan staat wat al binnen was in manifest en
    versions.json (atomair geschreven), en de volgende ronde haalt alleen de rest."""
    settings.clients_repo = "iemand/repo"
    assets = [
        {"name": n, "label": "0.3.0", "size": 2, "updated_at": "2026-12-01T08:00:00Z",
         "url": f"https://api.github.com/asset/{i}"}
        for i, n in enumerate(("platform-windows.exe", "platform-android.apk"))
    ]  # fmt: skip
    calls: list[str] = []
    broken = {"on": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/tags/clients-stabiel"):
            return httpx.Response(404)  # nog geen stabiele release
        if request.url.path.endswith("/releases/tags/clients"):
            return httpx.Response(200, json={"assets": assets})
        calls.append(request.url.path)
        if request.url.path.endswith("/1") and broken["on"]:
            return httpx.Response(502)
        return httpx.Response(200, content=b"PK")

    real = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(client_fetch.httpx, "AsyncClient", fake_client)
    with pytest.raises(httpx.HTTPStatusError):
        await client_fetch.fetch(settings)
    folder = client_fetch.apps_dir(settings)
    assert client_fetch.versions(folder) == {"platform-windows.exe": "0.3.0"}
    assert not list(folder.glob(".*.json.part"))
    broken["on"] = False
    calls.clear()
    assert await client_fetch.fetch(settings) == ["platform-android.apk"]
    assert calls == ["/asset/1"]


@pytest.mark.anyio
async def test_status_van_het_ophalen_voor_de_beheerder(client, admin, settings):
    """/apps bij een beheerder: wanneer de laatste ronde was en of ze mislukte; per app wanneer
    het bestand kwam."""
    headers, _ = admin
    r = await client.get("/api/v1/apps/status", headers=headers)
    assert r.status_code == 200 and r.json() == {"at": None, "error": None}
    client_fetch.record(settings, "GitHub antwoordt niet")
    got = (await client.get("/api/v1/apps/status", headers=headers)).json()
    assert got["error"] == "GitHub antwoordt niet" and got["at"].endswith("Z")
    client_fetch.record(settings, None)
    assert (await client.get("/api/v1/apps/status", headers=headers)).json()["error"] is None
    from tests.test_files import new_user

    user_headers = await new_user(client, headers, "gewoon@example.nl")
    assert (await client.get("/api/v1/apps/status", headers=user_headers)).status_code == 403
    folder = client_fetch.apps_dir(settings)
    (folder / "platform-android.apk").write_bytes(b"PK")
    apps = (await client.get("/api/v1/apps", headers=headers)).json()
    android = next(a for a in apps if a["id"] == "android")
    assert android["fetched_at"].endswith("Z")


@pytest.mark.anyio
async def test_een_map_zonder_rechten_zegt_wat_je_doet(client, admin, settings, monkeypatch):
    """Live in het cluster (1-12-2026): "Permission denied: '/data/apps'" omdat de gedeelde
    datamap van root is. Nu een duidelijke fout met het commando, en status.json kan niet."""
    headers, _ = admin
    monkeypatch.setattr(settings, "clients_repo", "voorbeeld/repo")
    monkeypatch.setattr(client_fetch.os, "access", lambda *a, **k: False)
    with pytest.raises(client_fetch.NoAccess, match="chown"):
        client_fetch.ready(settings.data_dir / "apps")
    r = await client.post("/api/v1/apps/refresh", headers=headers)
    assert r.status_code == 500
    body = r.json()["detail"]
    assert body["code"] == "clients_dir" and "mkdir -p <datamap>/apps" in body["message"]
