"""docs/api.md (BACKLOG punt 53): elk /api/v1-pad in de voorbeelden bestaat echt, met die
methode. Zo veroudert de pagina niet stil als een endpoint verhuist."""

from __future__ import annotations

import re
from pathlib import Path

from app.main import app
from app.plugins import catalog
from app.plugins.runtime import load

DOC = Path(__file__).resolve().parents[2] / "docs" / "api.md"


def _pattern(path: str) -> re.Pattern:
    return re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")


def _routes() -> list[tuple[str, re.Pattern]]:
    out = []
    for path, methods in app.openapi()["paths"].items():
        out += [(m.upper(), _pattern(path)) for m in methods]
    # De routes van plugins (zoals de agenda): de runtime koppelt ze pas als de plugin aan staat
    for plugin in catalog.PLUGINS:
        for ref in plugin.routers:
            for route in load(ref).routes:
                out += [(m, _pattern(route.path)) for m in getattr(route, "methods", ())]
    return out


def _calls(text: str) -> list[tuple[str, str]]:
    """(methode, pad) per curl-opdracht: -X, anders POST met -d/-T/--data-binary, anders GET."""
    joined = re.sub(r"\\\n\s*", " ", text)
    calls = []
    for line in joined.splitlines():
        if "curl " not in line:
            continue
        cmd = line[line.index("curl ") :].split(" | ")[0]
        m = re.search(r'"\$P(/api/v1/[^"?\s]*)', cmd)
        if not m:
            continue
        path = re.sub(r"\$\w+|<[^>]+>", "x", m.group(1))
        if x := re.search(r"-X (\w+)", cmd):
            method = x.group(1)
        elif re.search(r"\s(-d|--data-binary|-T)\s", cmd) and " -G " not in cmd:
            method = "POST"
        else:
            method = "GET"
        calls.append((method, path))
    return calls


def test_elk_pad_bestaat():
    routes = _routes()
    calls = _calls(DOC.read_text())
    assert len(calls) > 15
    missing = [
        (method, path)
        for method, path in calls
        if not any(m == method and p.match(path) for m, p in routes)
    ]
    assert missing == []
