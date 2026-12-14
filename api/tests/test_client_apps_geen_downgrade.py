"""Client-apps 14/12: nooit een oudere app over een nieuwere, op het platform (client_fetch) en
in de workflow (tools/release/clients_publish.py)."""

import importlib.util
import json
from pathlib import Path

import httpx
import pytest

from app import client_fetch

ROOT = Path(__file__).resolve().parents[2]


def _publish():
    spec = importlib.util.spec_from_file_location(
        "clients_publish", ROOT / "tools/release/clients_publish.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("older", [client_fetch.older, _publish().older])
def test_ouder(older):
    assert older("0.7.2+67", "0.8.0+69")
    assert not older("0.8.0+69", "0.7.2+67")
    assert not older("0.8.0+69", "0.8.0+69")
    # De code telt als beide er een hebben (zelfde naam, nieuwere build)
    assert older("0.8.0+68", "0.8.0+69")
    assert not older("0.8.0+70", "0.8.0+69")
    # Zonder code: de versie (desktop, of een label van voor 14/12)
    assert older("0.7.2", "0.8.0+69")
    assert older("0.3.9", "0.4.0")
    assert not older("0.10.0", "0.9.9")
    assert not older("v0.4.0", "0.4.0")


def _release(label: str, stamp: str) -> dict:
    return {
        "assets": [
            {
                "name": "platform-android.apk",
                "label": label,
                "size": 2,
                "updated_at": stamp,
                "url": "https://api.github.com/asset/1",
            }
        ]
    }


@pytest.mark.anyio
async def test_fetch_zet_geen_oudere_apk_over_een_nieuwere(settings, monkeypatch):
    settings.clients_repo = "iemand/repo"
    state = {"release": _release("0.8.0+69", "2026-12-13T20:00:00Z"), "body": b"N8"}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/releases/tags/clients-stabiel"):
            return httpx.Response(404)  # nog geen stabiele release
        if request.url.path.endswith("/releases/tags/clients"):
            return httpx.Response(200, json=state["release"])
        return httpx.Response(200, content=state["body"])

    real = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(client_fetch.httpx, "AsyncClient", fake_client)
    folder = client_fetch.apps_dir(settings)
    assert await client_fetch.fetch(settings) == ["platform-android.apk"]
    # Een werkbranch zette 0.7.2 in de release: het platform houdt 0.8.0
    state["release"] = _release("0.7.2+67", "2026-12-13T23:12:25Z")
    state["body"] = b"O7"
    assert await client_fetch.fetch(settings) == []
    assert client_fetch.versions(folder) == {"platform-android.apk": "0.8.0+69"}
    assert (folder / "platform-android.apk").read_bytes() == b"N8"
    # Een nieuwere wel
    state["release"] = _release("0.8.1+70", "2026-12-14T10:00:00Z")
    state["body"] = b"N9"
    assert await client_fetch.fetch(settings) == ["platform-android.apk"]
    assert client_fetch.versions(folder) == {"platform-android.apk": "0.8.1+70"}


def test_publish_slaat_een_oudere_over(monkeypatch, tmp_path, capsys):
    mod = _publish()
    calls: list[tuple[str, ...]] = []
    release = {"assets": [{"name": "platform-android.apk", "label": "0.8.0+69"}]}

    def gh(*args: str) -> str:
        calls.append(args)
        return json.dumps(release) if args[0] == "api" else ""

    monkeypatch.setattr(mod, "gh", gh)
    monkeypatch.setenv("GITHUB_REPOSITORY", "iemand/repo")
    apk = tmp_path / "platform-android.apk"
    apk.write_bytes(b"PK")
    assert mod.main(["--tag", "clients", "--version", "0.7.2+67", str(apk)]) == 0
    assert not [c for c in calls if c[:2] == ("release", "upload")]
    assert "niet gepubliceerd" in capsys.readouterr().out
    assert mod.main(["--tag", "clients", "--version", "0.8.1+70", str(apk)]) == 0
    assert ("release", "upload", "clients", f"{apk}#0.8.1+70", "--clobber") in calls
