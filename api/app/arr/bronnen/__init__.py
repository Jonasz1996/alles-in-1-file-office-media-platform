"""Plugin `ondertitelbronnen` (bugfixronde 1 van 8/12, punt 3): naast OpenSubtitles ook
ondertitels zoeken bij Podnapisi, Addic7ed (via de API van Gestdown, alleen series) en SubDL (met
een gratis API-sleutel). Eigen code, geen bibliotheek.

De ronde van app/arr/subs.py vraagt via het haakpunt `subtitle_source` om de bronnen; welke
ondertitel wint, beslist app/arr/subsource.py (`ranked`). Uit: alleen OpenSubtitles, en deze
modules worden niet geïmporteerd.
"""

from __future__ import annotations

from typing import Any

from app.arr.subsource import Source


def sources(options: dict[str, Any]) -> list[Source]:
    """De bronnen die aan staan (Beheer → Plugins → Extra ondertitelbronnen)."""
    from app.arr.bronnen import gestdown, podnapisi, subdl

    out: list[Source] = []
    if options.get("podnapisi", True):
        out.append(podnapisi.Podnapisi())
    if options.get("gestdown", True):
        out.append(gestdown.Gestdown())
    key = str(options.get("subdl_key") or "").strip()
    if key:
        out.append(subdl.SubDL(key))
    return out
