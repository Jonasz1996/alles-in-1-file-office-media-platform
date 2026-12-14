"""De belastingstest (e2e/perf/belasting.py, stappenplan fase 2) tegen de echte server op een
lege installatie: python -m app.serve als subproces (tests/search/server.App), het script in een
eigen proces. Marker belasting: niet in de gewone run.

    uv run pytest -m belasting tests/test_belasting.py -s
    BELASTING_ARGS="--uploads 50 --lijst-rps 200 --duur 30" uv run pytest -m belasting ...
    BELASTING_DATABASE_URL=postgresql+asyncpg://platform:platform@localhost/platform uv run ...

Met BELASTING_DATABASE_URL draait de server op die (lege) PostgreSQL-database in plaats van
SQLite.

Standaard klein (10 uploads van 1 MiB, 50 lijsten per seconde, 5 s): het script werkt en er is
geen fout (5xx). De echte getallen horen bij een run op de LXC (docs/runbooks/belasting.md).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.search.server import App, zonder_2fa

pytestmark = pytest.mark.belasting

SCRIPT = Path(__file__).resolve().parents[2] / "e2e" / "perf" / "belasting.py"
KLEIN = ["--uploads", "10", "--grootte", "1", "--lijst-rps", "50", "--lijst-clients", "5",
         "--duur", "5"]  # fmt: skip


def test_belasting_zonder_fouten(tmp_path):
    database_url = os.environ.get("BELASTING_DATABASE_URL", "")
    env = {"PLATFORM_DATABASE_URL": database_url} if database_url else None
    app = App(tmp_path / "data", tmp_path / "server.log", env)
    app.data_dir.mkdir()
    # Eén keer starten maakt de database; dan 2FA niet verplicht (anders mag het token van
    # setup alleen 2FA instellen) en opnieuw starten
    app.start()
    app.stop()
    zonder_2fa(app.data_dir / "platform.db", database_url)
    app.start()
    uit = tmp_path / "belasting.json"
    extra = shlex.split(os.environ.get("BELASTING_ARGS", "")) or KLEIN
    try:
        r = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--url", app.url, "--setup",
             "--email", "belasting@voorbeeld.nl", "--wachtwoord", "belasting-lang-genoeg",
             "--json", str(uit), *extra],
            capture_output=True, text=True, timeout=1800, check=False,
        )  # fmt: skip
    finally:
        app.stop()
    print(r.stdout)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:] + "\n" + app.tail()
    data = json.loads(uit.read_text())
    assert data["uploads"]["goed"] == data["uploads"]["n"]
    assert data["lijsten"]["verzoeken"] > 0 and not data["lijsten"]["fout"]
