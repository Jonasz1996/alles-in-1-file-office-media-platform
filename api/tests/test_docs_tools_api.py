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
