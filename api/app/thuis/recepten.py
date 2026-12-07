"""Recepten van een webpagina overnemen (zoals Mealie): de schema.org-Recipe in JSON-LD die bijna
elke receptensite meegeeft (en anders de microdata-velden niet: dan een fout). Plus het schalen
van ingrediënten naar een ander aantal porties."""

from __future__ import annotations

import html
import json
import re
from fractions import Fraction
from typing import Any

LD = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.S | re.I)
TAG = re.compile(r"<[^>]+>")


class NoRecipe(ValueError):
    pass


def _walk(node: Any):
    if isinstance(node, list):
        for x in node:
            yield from _walk(x)
    elif isinstance(node, dict):
        yield node
        for key in ("@graph", "mainEntity", "itemListElement"):
            if key in node:
                yield from _walk(node[key])


def _is_recipe(d: dict) -> bool:
    t = d.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(str(x).lower() == "recipe" for x in types)


def _text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return " ".join(_text(x) for x in v)
    if isinstance(v, dict):
        return _text(v.get("text") or v.get("name") or "")
    return html.unescape(TAG.sub("", str(v))).strip()


def _steps(v: Any) -> list[str]:
    out: list[str] = []
    if isinstance(v, str):
        return [s.strip() for s in re.split(r"\n+", html.unescape(TAG.sub("\n", v))) if s.strip()]
    for x in v if isinstance(v, list) else [v]:
        if isinstance(x, dict) and str(x.get("@type", "")).lower() == "howtosection":
            name = _text(x.get("name"))
            if name:
                out.append(f"## {name}")
            out.extend(_steps(x.get("itemListElement") or []))
        elif x:
            t = _text(x)
            if t:
                out.append(t)
    return out


def _minutes(v: Any) -> int | None:
    """Minuten uit een ISO-duur (PT1H30M, P0DT45M)."""
    s = str(v or "").upper()
    if not s.startswith("P"):
        return None
    date_part, _, time_part = s[1:].partition("T")
    d = re.search(r"(\d+)D", date_part)
    h = re.search(r"(\d+)H", time_part)
    mi = re.search(r"(\d+)M", time_part)
    total = (
        (int(d.group(1)) * 1440 if d else 0)
        + (int(h.group(1)) * 60 if h else 0)
        + (int(mi.group(1)) if mi else 0)
    )
    return total or None


def _servings(v: Any) -> int | None:
    if isinstance(v, list):
        v = v[0] if v else None
    m = re.search(r"\d+", str(v or ""))
    return int(m.group(0)) if m else None


def parse(page: str, url: str = "") -> dict[str, Any]:
    """{title, data} van het eerste recept op de pagina; NoRecipe als er geen is."""
    for block in LD.findall(page):
        try:
            doc = json.loads(block.strip())
        except ValueError:
            continue
        for d in _walk(doc):
            if not _is_recipe(d):
                continue
            image = d.get("image")
            if isinstance(image, list):
                image = image[0] if image else None
            if isinstance(image, dict):
                image = image.get("url")
            cats = d.get("recipeCategory")
            keywords = d.get("keywords")
            labels = (
                keywords
                if isinstance(keywords, list)
                else [k.strip() for k in str(keywords or "").split(",") if k.strip()]
            )
            data = {
                "porties": _servings(d.get("recipeYield")),
                "voorbereiding_min": _minutes(d.get("prepTime")),
                "bereiding_min": _minutes(d.get("cookTime")) or _minutes(d.get("totalTime")),
                "ingredienten": [
                    _text(x)
                    for x in d.get("recipeIngredient") or d.get("ingredients") or []
                    if _text(x)
                ],
                "stappen": "\n".join(_steps(d.get("recipeInstructions") or [])),
                "categorie": _text(cats[0] if isinstance(cats, list) and cats else cats),
                "labels": labels[:20],
                "bron": url or None,
                "foto_url": image if isinstance(image, str) and image.startswith("http") else None,
                "notities": _text(d.get("description"))[:2000],
            }
            return {
                "title": _text(d.get("name")) or "Recept",
                "data": {k: v for k, v in data.items() if v not in (None, "", [])},
            }
    raise NoRecipe("Op deze pagina staat geen recept dat we kunnen lezen")


QTY = re.compile(r"^\s*(\d+(?:[.,]\d+)?(?:\s*/\s*\d+)?|\d+\s+\d+/\d+|[½¼¾⅓⅔])")
UNICODE = {
    "½": Fraction(1, 2),
    "¼": Fraction(1, 4),
    "¾": Fraction(3, 4),
    "⅓": Fraction(1, 3),
    "⅔": Fraction(2, 3),
}


def _frac(s: str) -> Fraction | None:
    s = s.strip().replace(",", ".")
    if s in UNICODE:
        return UNICODE[s]
    try:
        if " " in s and "/" in s:
            whole, part = s.split(None, 1)
            return Fraction(int(whole)) + Fraction(part.replace(" ", ""))
        return Fraction(s.replace(" ", ""))
    except (ValueError, ZeroDivisionError):
        return None


def _fmt(f: Fraction) -> str:
    if f.denominator == 1:
        return str(f.numerator)
    v = float(f)
    return f"{v:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def scale(line: str, factor: float) -> str:
    """ "200 g bloem" × 1,5 → "300 g bloem"; zonder getal vooraan blijft de regel."""
    if factor == 1:
        return line
    m = QTY.match(line)
    if not m:
        return line
    f = _frac(m.group(1))
    if f is None:
        return line
    return _fmt(f * Fraction(factor).limit_denominator(100)) + line[m.end() :]


UNITS = (
    r"(?:kg|g|gr|gram|l|dl|cl|ml|el|tl|eetlepels?|theelepels?|kopjes?|stuks?|st|teentjes?"
    r"|blik(?:ken)?|snufje|cups?|tbsp|tsp|oz|lb)"
)


def split_amount(line: str) -> tuple[str, str]:
    """("200 g", "bloem") uit "200 g bloem" (voor de boodschappenlijst)."""
    m = re.match(
        r"^\s*([\d½¼¾⅓⅔][\d.,/ ]*\s*" + UNITS + r"?\.?)\s+(.*)$",
        line,
        re.I,
    )
    if not m:
        return "", line.strip()
    return m.group(1).strip(), m.group(2).strip()
