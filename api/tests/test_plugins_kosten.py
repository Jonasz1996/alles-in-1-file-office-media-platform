"""Uit = nul kost (docs/plugins.md, richtlijn 1 en 7): de modules van een plugin worden pas
geïmporteerd als hij aan staat. Een vaste poort (geen tijdmeting): telt in elke CI-run.

Elk geval in een eigen Python-proces, met een leeg sys.modules."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from app.plugins import catalog

API = Path(__file__).resolve().parents[1]


def _run(code: str):
    """Voert code uit in een nieuw proces; de laatste regel van stdout is JSON."""
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=API, capture_output=True, text=True, timeout=120
    )
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def _plugin_modules(plugin: catalog.Plugin) -> set[str]:
    return {ref.partition(":")[0] for ref in (*plugin.routers, *plugin.tasks)}


def test_de_kern_importeert_geen_enkele_plugin():
    """app.main laden (zoals de server dat doet) importeert geen router of taak van een plugin:
    die komen pas via app/plugins/runtime.py als de plugin aan staat."""
    loaded = set(_run("import sys, json, app.main; print(json.dumps(sorted(sys.modules)))"))
    for plugin in catalog.PLUGINS:
        wrong = _plugin_modules(plugin) & loaded
        assert not wrong, f"plugin {plugin.id}: {sorted(wrong)} zit in de kern (app/main.py)"


def test_runtime_importeert_alleen_wat_aan_staat(tmp_path):
    code = f"""
import asyncio, json, sys
from app.config import Settings
from app.main import app
from app.migrate import upgrade
from app.plugins import catalog, runtime

catalog.PLUGINS = (catalog.Plugin(id="demo", category="functie", menu="systeem",
    routers=("tests.plugin_demo:router",), tasks=("tests.plugin_demo:task",)),)

async def main(force):
    s = Settings(data_dir={str(tmp_path)!r}, web_dist={str(tmp_path / "web")!r},
                 jwt_secret="t" * 32, plugins_force=force)
    await upgrade(s)
    r = runtime.Runtime(app, s)
    await r.start()
    seen = "tests.plugin_demo" in sys.modules
    await r.stop()
    return seen

print(json.dumps([asyncio.run(main("uit")), asyncio.run(main("aan"))]))
"""
    # Eerst alles uit: de module is er niet. Daarna aan: wel
    assert _run(code) == [False, True]
