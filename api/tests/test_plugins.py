"""Plugins (docs/plugins.md, app/plugins, app/routers/plugins.py)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import re
import zipfile
from pathlib import Path

import pytest

from app import plugins
from app.main import app
from app.plugins import catalog, install, runtime
from tests import plugin_demo
from tests.factories import code_of
from tests.test_files import new_user

pytestmark = pytest.mark.anyio
ADMIN = "/api/v1/admin/plugins"


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


EDITOR_ZIP = _zip(
    {
        "demo-web-1.0/index.html": b"<html>demo</html>",
        "demo-web-1.0/app.wasm": b"\0asm" + b"x" * 100,
        "demo-web-1.0/.htaccess": b"deny",
        "anders/negeer.txt": b"nee",
    }
)

DEMO = catalog.Plugin(
    id="demo",
    category="functie",
    menu="tools",
    subgroup="web",
    routers=("tests.plugin_demo:router",),
    tasks=("tests.plugin_demo:task",),
    permissions=("achtergrond",),
)
EDITOR = catalog.Plugin(
    id="demo-editor",
    category="editor",
    menu="studio",
    asset=catalog.Asset(
        version="1.0",
        url="https://example.invalid/demo.zip",
        sha256=hashlib.sha256(EDITOR_ZIP).hexdigest(),
        size=len(EDITOR_ZIP),
        root="demo-web-1.0",
    ),
)
EXTRA = catalog.Plugin(id="demo-extra", category="functie", menu="systeem", requires=("demo",))


@pytest.fixture
async def rt(monkeypatch, settings, client):
    monkeypatch.setattr(catalog, "PLUGINS", (DEMO, EDITOR, EXTRA))
    plugin_demo.runs.clear()
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _fetch_ok(url: str):
    assert url == EDITOR.asset.url
    for i in range(0, len(EDITOR_ZIP), 50):
        yield EDITOR_ZIP[i : i + 50]


async def test_ingebouwd_standaard_aan_en_uit_is_echt_weg(client, admin, rt):
    headers, _ = admin
    # Standaard: ingebouwd = geïnstalleerd en aan (zo verandert er niets bij het bijwerken)
    assert (await client.get("/api/v1/demo-plugin", headers=headers)).json() == {"hallo": "plugin"}
    assert plugin_demo.runs == ["start"]
    on = (await client.get("/api/v1/plugins", headers=headers)).json()["on"]
    assert on == ["demo", "demo-extra"]

    body = (await client.get(ADMIN, headers=headers)).json()["plugins"]
    demo = next(p for p in body if p["id"] == "demo")
    assert demo["builtin"] and demo["installed"] and demo["enabled"] and demo["active"]
    assert demo["permissions"] == ["achtergrond"]
    editor = next(p for p in body if p["id"] == "demo-editor")
    assert not editor["installed"] and not editor["active"] and editor["size"] == len(EDITOR_ZIP)

    # Uit: geen route meer, de taak gestopt, en wat ervan afhangt ook uit
    r = await client.post(f"{ADMIN}/demo/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get("/api/v1/demo-plugin", headers=headers)).status_code == 404
    assert plugin_demo.runs == ["start", "stop"]
    assert "demo" not in rt.routes
    assert (await client.get("/api/v1/plugins", headers=headers)).json()["on"] == []

    # Weer aan: alles terug, zonder herstart
    assert (await client.post(f"{ADMIN}/demo/enable", headers=headers)).status_code == 200
    assert (await client.get("/api/v1/demo-plugin", headers=headers)).status_code == 200
    assert plugin_demo.runs == ["start", "stop", "start"]
    # De route staat vóór de catch-all van de web-app
    routes = app.router.routes
    [mine] = rt.routes["demo"]
    catch_all = next(
        i for i, r in enumerate(routes) if getattr(r, "path", None) == runtime.CATCH_ALL
    )
    assert routes.index(mine) < catch_all


async def test_verwijderen_en_opnieuw_installeren(client, admin, rt):
    headers, _ = admin
    r = await client.delete(f"{ADMIN}/demo", headers=headers)
    assert r.status_code == 200 and r.json()["installed"] is False
    r = await client.post(f"{ADMIN}/demo/enable", headers=headers)
    assert r.status_code == 409 and code_of(r) == "plugin_not_installed"
    r = await client.post(f"{ADMIN}/demo/install", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is True
    assert (await client.get("/api/v1/demo-plugin", headers=headers)).status_code == 200


async def test_alleen_beheerder(client, admin, rt):
    headers, _ = admin
    eva = await new_user(client, headers, "eva@example.nl")
    assert (await client.get(ADMIN, headers=eva)).status_code == 403
    assert (await client.post(f"{ADMIN}/demo/disable", headers=eva)).status_code == 403
    assert (await client.get("/api/v1/plugins", headers=eva)).status_code == 200
    assert (await client.get("/api/v1/plugins")).status_code == 401
    r = await client.post(f"{ADMIN}/bestaat-niet/install", headers=headers)
    assert r.status_code == 404 and code_of(r) == "plugin_not_found"


async def test_download_installeren_en_verwijderen(client, admin, rt, settings, monkeypatch):
    headers, _ = admin
    monkeypatch.setattr(install, "fetch", _fetch_ok)
    r = await client.post(f"{ADMIN}/demo-editor/install", headers=headers)
    assert r.status_code == 202 and r.json()["state"] == "installing"
    await install.wait("demo-editor")
    body = next(
        p
        for p in (await client.get(ADMIN, headers=headers)).json()["plugins"]
        if p["id"] == "demo-editor"
    )
    assert (
        body["state"] == "ok" and body["installed"] and body["active"] and body["version"] == "1.0"
    )

    root = plugins.asset_dir(settings, "demo-editor", "1.0")
    assert root is not None
    assert (root / "index.html").read_bytes() == b"<html>demo</html>"
    assert (root / "app.wasm.gz").is_file() and (root / "index.html.gz").is_file()
    assert not (root / ".htaccess").exists() and not (root / "negeer.txt").exists()
    assert list((settings.data_dir / "plugins" / ".tmp").iterdir()) == []

    r = await client.delete(f"{ADMIN}/demo-editor", headers=headers)
    assert r.status_code == 200 and r.json()["installed"] is False
    assert not (settings.data_dir / "plugins" / "demo-editor").exists()


async def test_download_met_verkeerde_sha256_installeert_niets(
    client, admin, rt, settings, monkeypatch
):
    headers, _ = admin

    async def fetch_bad(url):
        yield EDITOR_ZIP + b"extra"

    monkeypatch.setattr(install, "fetch", fetch_bad)
    assert (await client.post(f"{ADMIN}/demo-editor/install", headers=headers)).status_code == 202
    await install.wait("demo-editor")
    body = next(
        p
        for p in (await client.get(ADMIN, headers=headers)).json()["plugins"]
        if p["id"] == "demo-editor"
    )
    assert body["state"] == "error" and "Controlegetal" in body["error"] and not body["installed"]
    assert not (settings.data_dir / "plugins" / "demo-editor").exists()


async def test_installeren_uit_upload(client, admin, rt, settings):
    headers, _ = admin
    r = await client.post(f"{ADMIN}/demo-editor/upload", headers=headers, content=EDITOR_ZIP)
    assert r.status_code == 202, r.text
    await install.wait("demo-editor")
    assert plugins.asset_dir(settings, "demo-editor", "1.0") is not None
    r = await client.post(f"{ADMIN}/demo/upload", headers=headers, content=b"x")
    assert r.status_code == 409 and code_of(r) == "plugin_builtin"


def test_elke_plugin_heeft_een_plek_in_het_menu():
    """Tabbladbalk (testronde 8/12): elke plugin zegt in welke categorie hij hoort, en een kop
    binnen de categorie bestaat (Beheer → Plugins en het menu groeperen erop)."""
    menus = set(catalog.Menu.__args__)  # type: ignore[attr-defined]
    for p in catalog.PLUGINS:
        assert p.menu in menus, p.id
        assert p.subgroup == "" or p.subgroup in catalog.SUBGROUPS.get(p.menu, ()), p.id
    # Wat Jonas voorstelde: Recepten in Keuken, Budget in Geld, Websites volgen in Web. Jonas 8-12:
    # Werkplaats werd Studio en Tools, de Browser een eigen tabblad, Gaming bij Media (Games),
    # Inzichten in Beheer (systeem)
    place = {p.id: (p.menu, p.subgroup) for p in catalog.PLUGINS}
    assert place["thuis-recepten"] == ("thuis", "keuken")
    assert place["budget"] == ("thuis", "geld")
    assert place["websites"] == ("tools", "web")
    assert place["gesprekken"] == ("communicatie", "")
    assert place["photo-edit"] == ("studio", "image")
    assert place["diagrammen"] == ("studio", "document")
    assert place["opnsense"] == ("tools", "netwerk")
    assert place["qr-codes"] == ("tools", "")
    assert place["chromium"] == ("browser", "")
    assert place["gaming"] == ("media", "")
    assert place["camera"] == ("camera", "")  # Jonas 8-12: Camera's een eigen tabblad
    assert place["inzichten"] == ("systeem", "")
    # Elke editor (een plugin met download van de soort editor) staat in Studio
    assert all(p.menu == "studio" for p in catalog.PLUGINS if p.category == "editor")


def test_platform_bijwerken_zet_de_mappen_van_elke_plugin_klaar():
    """Bugfixronde 8/12 punt 1 (/data/vaultx: Permission denied): het cluster-script maakt elke
    eigen map van een plugin (`data_dirs`) met eigenaar 10001; een nieuwe plugin met een eigen map
    moet in die lijst staan."""
    script = Path(__file__).resolve().parents[2] / "infra/cluster/platform-bijwerken.sh"
    line = next(x for x in script.read_text().splitlines() if x.startswith("for map in apps "))
    known = set(line.removeprefix("for map in ").split(";")[0].split())
    wanted = {d for p in catalog.PLUGINS for d in p.data_dirs}
    assert wanted and wanted <= known, wanted - known


def test_eigen_map_van_een_plugin_wijkt_uit_als_de_datamap_niet_schrijfbaar_is(
    tmp_path, monkeypatch
):
    """Zonder rechten op data_dir (het cluster: de gedeelde map is van root) komen de bestanden in
    data_dir/plugins/_data/<naam>; daar blijven ze, ook als data_dir/<naam> later wel kan."""
    from app import plugins

    settings = type("S", (), {"data_dir": tmp_path})()
    monkeypatch.setattr(plugins, "plugins_dir", lambda s: tmp_path / "plugins")
    # Gewoon: data_dir/<naam>
    assert plugins.state_dir(settings, "gewoon") == tmp_path / "gewoon"
    # Bestaat maar is niet schrijfbaar (van root), ook als os.access ja zegt (FUSE zoals de weed
    # mount; bugfixronde 1 van 8/12): de proef met een echt bestand faalt, dus uitwijken
    (tmp_path / "vaultx").mkdir()
    real_write = Path.write_bytes

    def write(self, data):
        if self.parent == tmp_path / "vaultx":
            raise PermissionError(13, "Permission denied", str(self))
        return real_write(self, data)

    monkeypatch.setattr(Path, "write_bytes", write)
    assert plugins.os.access(tmp_path / "vaultx", os.W_OK)
    spare = tmp_path / "plugins" / "_data" / "vaultx"
    assert plugins.state_dir(settings, "vaultx") == spare and spare.is_dir()
    assert not list((tmp_path / "vaultx").iterdir())  # geen proefbestand achtergebleven
    # Later wel schrijfbaar: de bestanden staan al in de uitwijkmap, dus die blijft
    monkeypatch.setattr(Path, "write_bytes", real_write)
    assert plugins.state_dir(settings, "vaultx") == spare

    # Een map maken mag niet: ook uitwijken
    def nee(self, *a, **k):
        raise PermissionError(13, "Permission denied", str(self))

    real = Path.mkdir
    monkeypatch.setattr(
        Path,
        "mkdir",
        lambda self, *a, **k: nee(self) if self == tmp_path / "sync" else real(self, *a, **k),
    )
    assert plugins.state_dir(settings, "sync") == tmp_path / "plugins" / "_data" / "sync"


def test_het_menu_van_de_web_app_klopt_met_de_manifesten():
    """web/src/nav/apps.ts (één regel per app): een app van een plugin staat in de categorie en
    onder de kop uit het manifest van die plugin, en elke plugin die hij noemt, bestaat."""
    src = (Path(__file__).resolve().parents[2] / "web/src/nav/apps.ts").read_text()
    rows = [line for line in src.splitlines() if line.strip().startswith('{ id: "')]
    assert len(rows) >= 40
    known = catalog.by_id()
    checked = 0
    for row in rows:
        app = re.search(r'id: "([a-z0-9-]+)"', row)
        cat = re.search(r'cat: "([a-z]+)"', row)
        assert app and cat, row
        sub = re.search(r'sub: "([a-z0-9]+)"', row)
        names = re.search(r"plugins: \[([^\]]*)\]", row)
        for name in re.findall(r'"([a-z0-9-]+)"', names.group(1)) if names else []:
            assert name in known, (app.group(1), name)
            place = (known[name].menu, known[name].subgroup)
            assert place == (cat.group(1), sub.group(1) if sub else ""), (app.group(1), name, place)
            checked += 1
    assert checked >= 45


def test_uitpakken_weigert_paden_buiten_de_map(tmp_path):
    bad = tmp_path / "bad.zip"
    bad.write_bytes(_zip({"../weg.txt": b"x", "index.html": b"y"}))
    asset = catalog.Asset(version="1", url="", sha256="", size=1)
    with pytest.raises(install.InstallError):
        install.unpack(bad, asset, tmp_path / "uit")
    assert not (tmp_path / "weg.txt").exists()


async def test_kapotte_plugin_laat_de_kern_draaien(client, admin, monkeypatch, settings):
    headers, _ = admin
    broken = catalog.Plugin(
        id="kapot", category="functie", menu="systeem", routers=("tests.bestaat_niet:router",)
    )
    monkeypatch.setattr(catalog, "PLUGINS", (broken,))
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    try:
        await r.start()
        assert "Koppelen mislukt" in r.failures["kapot"]
        body = (await client.get(ADMIN, headers=headers)).json()["plugins"]
        assert "Koppelen mislukt" in body[0]["failure"]
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    finally:
        await r.stop()
        del app.state.plugins


async def test_koppelen_wikkelt_de_lifespan_niet_steeds_opnieuw_in(rt):
    """include_router (FastAPI 0.150+) zet de lifespan van de app in die van de router. Elke
    koppeling deed dat opnieuw; met een app die vaak start (de tests) groeide dat tot een
    RecursionError bij het starten. De lifespan blijft wat hij was."""
    voor = app.router.lifespan_context
    for _ in range(3):
        await rt.sync({"demo": {"installed": True, "enabled": False}})
        await rt.sync({"demo": {"installed": True, "enabled": True}})
    assert "demo" in rt.routes
    assert app.router.lifespan_context is voor


def test_stable_ids_exist_and_new_plugins_are_experimental() -> None:
    """Jonas 14/12: plugins die nog niet stabiel zijn, krijgen het label 'Experimental'."""
    from app.plugins import catalog

    ids = {p.id for p in catalog.PLUGINS}
    assert catalog.STABLE <= ids
    assert not catalog.by_id()["agenda"].experimental
    assert catalog.by_id()["jarvis"].experimental


async def test_een_lezer_van_voor_de_wijziging_zet_de_oude_stand_niet_terug(
    rt, settings, monkeypatch
):
    """Een achtergrondtaak die de rij las net voor een store(), zette daarna de oude stand in het
    geheugen tot CACHE_S later (CI 17/12: meldingen aan, maar current() zag ze nog uit)."""
    from tests.factories import maker as maker_of

    maker = maker_of(settings)
    plugins.reset_cache()
    async with maker() as s:
        await plugins.store(s, "demo", enabled=True)
    oud_get = None
    gelezen = asyncio.Event()
    verder = asyncio.Event()

    async def trage_lezer() -> None:
        async with maker() as s:
            nonlocal oud_get
            oud_get = s.get

            async def get(*args, **kwargs):
                row = await oud_get(*args, **kwargs)
                gelezen.set()
                await verder.wait()  # de store gebeurt nu
                return row

            monkeypatch.setattr(s, "get", get)
            await plugins.read(s, fresh=True)

    taak = asyncio.create_task(trage_lezer())
    await gelezen.wait()
    async with maker() as s:
        await plugins.store(s, "demo", enabled=False)
    verder.set()
    await taak
    assert plugins.current()["demo"]["enabled"] is False
