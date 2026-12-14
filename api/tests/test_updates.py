"""Plugin updates (app/updates.py, routers/updates.py): versies vergelijken, releases van een
nep-GitHub, de knop alleen zonder ClusterForge en met de updater van install.sh, en de aanvraag
die de host oppikt."""

from __future__ import annotations

import json

import pytest

from app import __version__, updates
from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
API = "/api/v1/updates"


def test_manifest():
    p = catalog.by_id()["updates"]
    assert p.builtin and p.default_on and p.migrations == ()
    assert p.routers == ("app.routers.updates:router",) and p.menu == "systeem"
    keys = {o.key for o in p.options}
    assert {"releases", "docs_url", "sponsor_url", "koffie_url", "clusterforge_url"} <= keys
    # Jonas 14/12: de twee knoppen staan standaard ingevuld (leegmaken haalt ze weg)
    defaults = {o.key: o.default for o in p.options}
    assert defaults["sponsor_url"] == "https://github.com/sponsors/Jonasz1996"
    assert defaults["koffie_url"] == "https://buymeacoffee.com/jbogaertlabs"


def test_semver_en_bron():
    assert updates.newer("v99.0.0") and not updates.newer("0.0.1")
    assert updates.newer("1.0.0", "1.0.0-rc.1") and not updates.newer("1.0.0-rc.1", "1.0.0")
    assert updates.semver("clients") is None and not updates.newer("clients")
    assert updates.repo_of("https://github.com/org/repo.git") == "org/repo"
    assert updates.repo_of("org/repo") == "org/repo"
    assert updates.repo_of("org/repo; rm -rf /") == ""
    assert updates.safe_url("javascript:alert(1)") == "" and updates.safe_url("https://x.be/a")
    assert updates.TAG_RE.match("v1.2.3") and not updates.TAG_RE.match("--upload-pack=x")


RELEASES = [
    {"tag_name": "clients", "name": "apps", "body": "", "draft": False, "prerelease": False},
    {"tag_name": "v0.1.0", "name": "oud", "body": "", "draft": False, "prerelease": False},
    {"tag_name": "v99.1.0-rc.1", "name": "rc", "body": "", "draft": False, "prerelease": True},
    {
        "tag_name": "v99.0.0",
        "name": "Nieuw",
        "body": "## Nieuw\n- iets",
        "draft": False,
        "prerelease": False,
        "html_url": "https://github.com/o/r/releases/tag/v99.0.0",
        "published_at": "2026-12-13T10:00:00Z",
    },
    {"tag_name": "v100.0.0", "name": "draft", "body": "", "draft": True, "prerelease": False},
]


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def nep(monkeypatch):
    calls = []

    async def fetch(url, params=None):
        calls.append(url)
        return RELEASES

    updates.reset_cache()
    monkeypatch.setattr(updates, "fetch_json", fetch)
    yield calls
    updates.reset_cache()


async def test_overzicht_en_releases(client, admin, rt, nep, settings):
    headers, _ = admin
    r = await client.get(API, headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["version"] == __version__ and body["managed_by"] is None
    assert body["self_update"] is False
    assert body["coffee_url"] == "https://buymeacoffee.com/jbogaertlabs"
    assert body["sponsor_url"] == "https://github.com/sponsors/Jonasz1996"
    assert body["docs_url"].startswith("https://github.com/")

    # De commit en builddatum uit versie.json van install.sh (zonder PLATFORM_COMMIT)
    if not settings.commit:
        updates.updates_dir(settings).mkdir(parents=True, exist_ok=True)
        (updates.updates_dir(settings) / "versie.json").write_text(
            '{"commit": "abc123", "build_date": "2026-12-13T12:00:00Z"}', encoding="utf-8"
        )
        body = (await client.get(API, headers=headers)).json()
        assert body["commit"] == "abc123" and body["build_date"] == "2026-12-13T12:00:00Z"

    r = await client.get(f"{API}/releases", headers=headers)
    data = r.json()
    tags = [x["tag"] for x in data["releases"]]
    assert tags == ["v99.0.0", "v0.1.0"]  # geen clients, geen draft, geen voorversie
    assert data["latest"]["tag"] == "v99.0.0" and "## Nieuw" in data["latest"]["notes"]
    # Uit de cache
    await client.get(f"{API}/releases", headers=headers)
    assert len(nep) == 1
    await client.get(f"{API}/releases", params={"vernieuwen": 1}, headers=headers)
    assert len(nep) == 2


async def test_zelfupdate_alleen_met_updater(client, admin, rt, nep, settings):
    headers, _ = admin
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates_no_updater"

    d = updates.updates_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    (d / "updater.json").write_text(
        json.dumps({"versie": 1, "origin": "https://github.com/x/y.git"})
    )
    r = await client.get(API, headers=headers)
    assert r.json()["self_update"] is True and r.json()["origin_differs"] is True

    r = await client.post(f"{API}/start", json={"tag": "v5.0.0"}, headers=headers)
    assert r.status_code == 404  # geen release
    r = await client.post(f"{API}/start", json={"tag": "--x"}, headers=headers)
    assert r.status_code == 422
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 202, r.text
    req = json.loads((d / "aanvraag.json").read_text())
    assert req["tag"] == "v99.0.0" and req["door"]
    # Een tweede keer: er loopt al een
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates_running"

    (d / "aanvraag.json").unlink()
    (d / "status.json").write_text(json.dumps({"state": "teruggerold", "naar": "v99.0.0"}))
    (d / "laatste.log").write_text("regel 1\nregel 2\n")
    r = await client.get(API, headers=headers)
    assert r.json()["status"]["state"] == "teruggerold" and r.json()["running"] is False
    r = await client.get(f"{API}/log", headers=headers)
    assert r.json()["lines"] == ["regel 1", "regel 2"]


async def test_cluster_beheerd_door_clusterforge(client, admin, rt, nep, settings, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(settings, "mode", "cluster")
    d = updates.updates_dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    (d / "updater.json").write_text("{}")
    r = await client.get(API, headers=headers)
    assert r.json()["managed_by"] == "clusterforge" and r.json()["self_update"] is False
    r = await client.post(f"{API}/start", json={"tag": "v99.0.0"}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "updates_managed"


async def test_alleen_beheerder(client, rt):
    r = await client.get(API)
    assert r.status_code == 401
