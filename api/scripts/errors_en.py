"""De Engelse foutteksten van de web-app (web/src/i18n/errors/*.ts) als app/errors_en.json, voor
de API zelf (online-test 13/12: met Accept-Language: en bleven de API-fouten Nederlands).

    cd api && python scripts/errors_en.py

tests/test_error_catalog.py kijkt na dat het bestand gelijk is aan de catalogi."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

API = Path(__file__).resolve().parents[1]
CATALOGS = API.parent / "web" / "src" / "i18n" / "errors"
TARGET = API / "app" / "errors_en.json"
ENTRY = re.compile(
    r"([A-Za-z0-9_]+)\s*:\s*\{\s*en\s*:\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`[^`]*`)", re.S
)
# Commentaar weg, maar niet binnen een tekst ("https://..." is geen commentaar)
COMMENT = re.compile(r"(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|`[^`]*`)|//[^\n]*|/\*.*?\*/", re.S)


def _strip(text: str) -> str:
    return COMMENT.sub(lambda m: m.group(1) or "", text)


def collect() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in sorted(CATALOGS.glob("*.ts")):
        text = _strip(path.read_text(encoding="utf-8"))
        for m in ENTRY.finditer(text):
            raw = m.group(2)
            out[m.group(1)] = re.sub(r"\\(.)", r"\1", raw[1:-1])
    return dict(sorted(out.items()))


def render(entries: dict[str, str]) -> str:
    return json.dumps(entries, ensure_ascii=False, indent=0, sort_keys=True) + "\n"


if __name__ == "__main__":
    TARGET.write_text(render(collect()), encoding="utf-8")
    print(f"{TARGET.relative_to(API)}: {len(collect())} teksten", file=sys.stderr)
