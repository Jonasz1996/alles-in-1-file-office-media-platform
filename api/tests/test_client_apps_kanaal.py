"""Client-apps 14/12: kanaal stabiel (release clients-stabiel, tags clients-v*) en test (release
clients) per toestel."""

import json

import httpx
import pytest

from app import client_fetch


def _put(folder, name: str, body: bytes, version: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(body)
    known = client_fetch.versions(folder)
    known[name] = version
    (folder / "versions.json").write_text(json.dumps(known))


@pytest.mark.anyio
async def test_stabiel_en_test_met_terugval(client, admin, settings):
    headers, _ = admin
    test = client_fetch.apps_dir(settings)
    stable = client_fetch.apps_dir(settings, "stabiel")
    assert stable == test / "stabiel"
    _put(test, "platform-android.apk", b"T1", "0.8.2+71")
    _put(test, "platform-windows.exe", b"W1", "0.4.1")
    _put(stable, "platform-android.apk", b"S1", "0.8.1+70")

    async def versions(q: str = "") -> dict:
        r = await client.get(f"/api/v1/apps/versions{q}")
        assert r.status_code == 200
        out = r.json()
        out.pop("webos", None)
        return out

    # Zonder kanaal: test (zoals de apps van voor 14/12)
    assert await versions() == {"android": "0.8.2+71", "windows": "0.4.1"}
    assert await versions("?kanaal=test") == {"android": "0.8.2+71", "windows": "0.4.1"}
    # Stabiel: Android uit clients-stabiel, Windows heeft nog geen stabiele: die van test
    assert await versions("?kanaal=stabiel") == {"android": "0.8.1+70", "windows": "0.4.1"}
    assert (await client.get("/api/v1/apps/versions?kanaal=raar")).status_code == 422

    r = await client.get("/api/v1/apps/file/platform-android.apk?kanaal=stabiel", headers=headers)
    assert r.content == b"S1"
    r = await client.get("/api/v1/apps/file/platform-android.apk", headers=headers)
    assert r.content == b"T1"
    r = await client.get("/api/v1/apps/file/platform-windows.exe?kanaal=stabiel", headers=headers)
    assert r.content == b"W1"

    import hashlib

    sums = (await client.get("/api/v1/apps/sha256?kanaal=stabiel")).json()
    assert sums["android"] == hashlib.sha256(b"S1").hexdigest()
    assert sums["windows"] == hashlib.sha256(b"W1").hexdigest()

    apps = {a["id"]: a for a in (await client.get("/api/v1/apps", headers=headers)).json()}
    assert apps["android"]["version"] == "0.8.2+71"
    assert apps["android"]["stable_version"] == "0.8.1+70"
    assert apps["android"]["stable_file"].endswith("?kanaal=stabiel")
    assert apps["windows"]["stable_version"] is None


@pytest.mark.anyio
async def test_fetch_haalt_beide_kanalen(settings, monkeypatch):
    settings.clients_repo = "iemand/repo"

    def release(label: str, n: int) -> dict:
        return {
            "assets": [
                {
                    "name": "platform-android.apk",
                    "label": label,
                    "size": 2,
                    "updated_at": "2026-12-14T08:00:00Z",
                    "url": f"https://api.github.com/asset/{n}",
                }
            ]
        }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/releases/tags/clients-stabiel"):
            return httpx.Response(200, json=release("0.8.1+70", 2))
        if path.endswith("/releases/tags/clients"):
            return httpx.Response(200, json=release("0.8.2+71", 1))
        return httpx.Response(200, content=b"S1" if path.endswith("/2") else b"T1")

    real = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(client_fetch.httpx, "AsyncClient", fake_client)
    got = await client_fetch.fetch(settings)
    assert got == ["platform-android.apk", "stabiel/platform-android.apk"]
    test = client_fetch.apps_dir(settings)
    stable = client_fetch.apps_dir(settings, "stabiel")
    assert (test / "platform-android.apk").read_bytes() == b"T1"
    assert (stable / "platform-android.apk").read_bytes() == b"S1"
    assert client_fetch.versions(stable) == {"platform-android.apk": "0.8.1+70"}


@pytest.mark.anyio
async def test_handtekening_van_de_desktop_app(client, admin, settings):
    """De desktop-app 0.4.2 haalt <naam>.sig (minisign) naast het installatiebestand."""
    headers, _ = admin
    test = client_fetch.apps_dir(settings)
    _put(test, "platform-windows.exe", b"W1", "0.4.2")
    _put(test, "platform-windows.exe.sig", b"c2ln", "0.4.2")
    assert "platform-windows.exe.sig" in client_fetch.NAMES
    assert "platform-android.apk.sig" not in client_fetch.NAMES
    r = await client.get(
        "/api/v1/apps/file/platform-windows.exe.sig?kanaal=stabiel", headers=headers
    )
    assert r.status_code == 200 and r.content == b"c2ln"
    r = await client.get("/api/v1/apps/file/iets.sig", headers=headers)
    assert r.status_code == 404
    # De lijst en de versies tonen alleen de apps zelf
    assert "windows.exe.sig" not in json.dumps((await client.get("/api/v1/apps/versions")).json())
