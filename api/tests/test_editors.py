"""De editors in de browser als plugins (app/routers/editors.py, docs/plugins.md): /editors/<soort>/
bestaat alleen als de plugin aan staat, met een eigen CSP en alleen in een frame van onszelf."""

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import plugins
from app.db import get_engine
from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_standaard_niet_geinstalleerd(client, admin, rt):
    headers, _ = admin
    body = (await client.get("/api/v1/admin/plugins", headers=headers)).json()["plugins"]
    editors = {p["id"]: p for p in body if p["category"] == "editor"}
    assert set(editors) == {
        "video-edit",
        "vector-edit",
        "doc-edit",
        "sheet-edit",
        "slides-edit",
        "pdf-edit",
        "photo-edit",
        "layout-edit",
        "effects-edit",
        "raw-edit",
        "audio-edit",
        "cad-edit",
        "ui-design",
        "material-edit",
        "texture-paint",
    }
    assert not any(p["installed"] or p["builtin"] for p in editors.values())
    assert editors["vector-edit"]["size"] > 60_000_000
    # Uit: geen route; de catch-all geeft ook geen index.html
    r = await client.get("/editors/video/")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "not_found"
    on = (await client.get("/api/v1/plugins", headers=headers)).json()["on"]
    assert [i for i in on if not catalog.by_id()[i].builtin] == []


async def test_de_video_editor(client, admin, rt, settings, tmp_path):
    headers, _ = admin
    site = settings.data_dir / "plugins" / "video-edit" / "0.21.0"
    site.mkdir(parents=True)
    (site / "index.html").write_text("<!doctype html><script>1</script>")
    (site / "app_bg.wasm").write_bytes(b"\0asm\1\0\0\0")
    (site / "app.js").write_text("export default 1")
    (settings.data_dir / "geheim.txt").write_text("nee")
    async with async_sessionmaker(get_engine(settings))() as session:
        await plugins.store(session, "video-edit", installed=True, enabled=True, version="0.21.0")
    await rt.refresh()

    r = await client.get("/editors/video/")
    assert r.status_code == 200 and r.text.startswith("<!doctype html>")
    csp = r.headers["content-security-policy"]
    assert "'wasm-unsafe-eval'" in csp and "frame-ancestors 'self'" in csp
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"

    r = await client.get("/editors/video/app_bg.wasm?v=abc")
    assert r.headers["content-type"] == "application/wasm"
    assert "immutable" in r.headers["cache-control"]
    r = await client.get("/editors/video/app.js")
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache"  # zonder ?v= niet voor altijd

    # app/snippets/… dat alleen bovenaan staat (PhotoCraft 0.23.1): het bestand van bovenaan
    (site / "snippets" / "eframe-1").mkdir(parents=True)
    (site / "snippets" / "eframe-1" / "inline0.js").write_text("export const x = 1")
    r = await client.get("/editors/video/app/snippets/eframe-1/inline0.js")
    assert r.status_code == 200 and r.text == "export const x = 1"

    for bad in (
        "/editors/video/../../geheim.txt",
        "/editors/video/nope.js",
        "/editors/video/app/snippets/../../../geheim.txt",
        "/editors/video/app/snippets/nope.js",
    ):
        assert (await client.get(bad)).status_code == 404, bad
    # Tekenen staat nog uit: geen route
    assert (await client.get("/editors/vector/")).status_code == 404
    assert (await client.get("/editors")).status_code == 404
    on = (await client.get("/api/v1/plugins", headers=headers)).json()["on"]
    assert [i for i in on if not catalog.by_id()[i].builtin] == ["video-edit"]

    # Uit: weg, de bestanden blijven; verwijderen: de bestanden weg
    assert (
        await client.post("/api/v1/admin/plugins/video-edit/disable", headers=headers)
    ).status_code == 200
    assert (await client.get("/editors/video/")).status_code == 404
    assert site.is_dir()
    assert (
        await client.delete("/api/v1/admin/plugins/video-edit", headers=headers)
    ).status_code == 200
    assert not site.exists()


async def test_aan_zonder_bestanden(client, admin, rt, settings):
    async with async_sessionmaker(get_engine(settings))() as session:
        await plugins.store(session, "vector-edit", installed=True, enabled=True, version="0.25.1")
    await rt.refresh()
    r = await client.get("/editors/vector/")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "editor_missing"


def test_elke_editor_heeft_een_router_en_een_vaste_download():
    """Elke editor-plugin wijst naar een router die bestaat, en zijn download is vast (https,
    versie in het adres, sha256 van 64 tekens). De pagina in de web-app (tools/craft) kent
    dezelfde ids en soorten; Video monteren en Tekenen hebben een eigen pagina."""
    from pathlib import Path

    from app.plugins import catalog
    from app.plugins.runtime import load

    web = (Path(__file__).resolve().parents[2] / "web/src/tools/craft/CraftEditor.tsx").read_text()
    for plugin in catalog.PLUGINS:
        if plugin.category != "editor":
            continue
        [ref] = plugin.routers
        assert load(ref) is not None
        kind = ref.rpartition(":")[2]
        if kind not in ("video", "vector"):
            assert f'id: "{plugin.id}", kind: "{kind}"' in web, plugin.id
        asset = plugin.asset
        assert asset is not None and asset.url.startswith("https://github.com/storytold/")
        assert f"/v{asset.version}/" in asset.url and asset.version == plugin.version
        assert len(asset.sha256) == 64 and asset.size > 1_000_000


async def test_een_map_zonder_rechten_zegt_wat_je_doet(client, admin, rt, settings, monkeypatch):
    """Live in het cluster (1-12-2026): "[Errno 13] Permission denied: '/data/plugins'" omdat de
    gedeelde datamap van root is. Nu een fout met het commando in /beheer."""
    from app import client_fetch
    from app.plugins import install

    monkeypatch.setattr(client_fetch.os, "access", lambda *a, **k: False)
    plugin = catalog.by_id()["video-edit"]

    async def never(url: str):
        raise AssertionError("mag niet downloaden")
        yield b""

    await install.run(settings, plugin, never)
    headers, _ = admin
    got = next(
        p
        for p in (await client.get("/api/v1/admin/plugins", headers=headers)).json()["plugins"]
        if p["id"] == "video-edit"
    )
    assert got["state"] == "error" and got["installed"] is False
    assert "chown" in got["error"] and "<datamap>/plugins" in got["error"]
