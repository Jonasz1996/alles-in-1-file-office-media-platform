"""docs/tools-api.md noemt elke route onder /api/v1/tools (backlog-tools punt 74): een nieuwe
route zonder regel in het overzicht laat deze test falen."""

from __future__ import annotations

from pathlib import Path

from app.main import app

DOC = Path(__file__).resolve().parents[2] / "docs" / "tools-api.md"


def test_elke_tools_route_staat_in_het_overzicht():
    text = DOC.read_text(encoding="utf-8")
    paths = sorted(p for p in app.openapi()["paths"] if p.startswith("/api/v1/tools"))
    assert paths, "geen tools-routes gevonden"
    missing = [p for p in paths if f" {p}`" not in text]
    assert not missing, f"niet in docs/tools-api.md: {missing}"


def test_de_curl_voorbeelden_kloppen():
    """Elke route in een curl-voorbeeld bestaat (met POST), en de opts zijn geldige JSON."""
    import json
    import re

    text = DOC.read_text(encoding="utf-8")
    api = app.openapi()["paths"]
    calls = re.findall(r'curl -s "\$SERVER(/api/v1/[^"]+)"', text)
    assert len(calls) >= 4
    templates = [
        (re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", p) + "$"), ops) for p, ops in api.items()
    ]
    for path in calls:
        assert any(rx.match(path) and "post" in ops for rx, ops in templates), path
    for opts in re.findall(r"-F 'opts=(\{.*?\})'", text):
        assert isinstance(json.loads(opts), dict), opts


def test_elke_pdf_bewerking_staat_in_de_tabel():
    """docs/tools-api.md heeft een tabel met elke PDF-bewerking (backlog-tools punt 109)."""
    from app.routers.pdf_tools import OPS

    text = DOC.read_text(encoding="utf-8")
    missing = [op for op in (*OPS, "info", "inspect", "thumbs") if f"| `{op}` |" not in text]
    assert not missing, f"niet in de tabel van docs/tools-api.md: {missing}"
