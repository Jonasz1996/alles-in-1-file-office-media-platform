"""Recepten van een webpagina overnemen (zoals Mealie en Nextcloud Cookbook): de schema.org-Recipe
in JSON-LD die bijna elke receptensite meegeeft, en anders de microdata (itemprop). Hetzelfde
formaat als recipe.json van Nextcloud Cookbook (overnemen en exporteren: cookbook.py). Plus het
schalen van ingrediënten naar een ander aantal porties."""

from __future__ import annotations

import html
import json
import re
from fractions import Fraction
from html.parser import HTMLParser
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


NUTRITION = {
    "calories": "Energie",
    "carbohydrateContent": "Koolhydraten",
    "sugarContent": "Suikers",
    "fatContent": "Vet",
    "saturatedFatContent": "Verzadigd vet",
    "unsaturatedFatContent": "Onverzadigd vet",
    "transFatContent": "Transvet",
    "proteinContent": "Eiwit",
    "fiberContent": "Vezels",
    "sodiumContent": "Natrium",
    "cholesterolContent": "Cholesterol",
    "servingSize": "Portie",
}
NUTRITION_BACK = {v.lower(): k for k, v in NUTRITION.items()}


def _list(v: Any) -> list[str]:
    """Een lijst teksten uit een lijst, een tekst met komma's of één waarde."""
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return [t for x in v if (t := _text(x))]
    if isinstance(v, str) and "," in v:
        return [t for x in v.split(",") if (t := _text(x))]
    t = _text(v)
    return [t] if t else []


def _image(v: Any) -> str | None:
    if isinstance(v, list):
        v = v[0] if v else None
    if isinstance(v, dict):
        v = v.get("url") or v.get("contentUrl")
    return v if isinstance(v, str) and v.startswith(("http://", "https://")) else None


def _nutrition(v: Any) -> list[str]:
    """ "Energie: 250 kcal" per regel (schema.org NutritionInformation)."""
    if not isinstance(v, dict):
        return []
    out = []
    for key, name in NUTRITION.items():
        t = _text(v.get(key))
        if t:
            out.append(f"{name}: {t}")
    return out


def recipe_data(d: dict[str, Any], url: str = "") -> dict[str, Any]:
    """{title, data} uit een schema.org-Recipe (JSON-LD van een site, of recipe.json van
    Nextcloud Cookbook: dat is hetzelfde formaat)."""
    cats = d.get("recipeCategory")
    total = _minutes(d.get("totalTime"))
    prep = _minutes(d.get("prepTime"))
    cook = _minutes(d.get("cookTime"))
    data = {
        "porties": _servings(d.get("recipeYield")),
        "voorbereiding_min": prep,
        "bereiding_min": cook or (None if prep else total),
        "totaal_min": total if total and total != (prep or 0) + (cook or 0) else None,
        "ingredienten": _list(d.get("recipeIngredient") or d.get("ingredients") or [])[:300],
        "stappen": "\n".join(_steps(d.get("recipeInstructions") or [])),
        "gereedschap": _list(d.get("tool") or d.get("tools"))[:100],
        "voeding": _nutrition(d.get("nutrition")),
        "categorie": _text(cats[0] if isinstance(cats, list) and cats else cats),
        "labels": _list(d.get("keywords"))[:30],
        "bron": (url or _text(d.get("url")) or None),
        "foto_url": _image(d.get("image")),
        "notities": _text(d.get("description"))[:2000],
    }
    if data["bron"] and not str(data["bron"]).startswith(("http://", "https://")):
        data["bron"] = None
    return {
        "title": _text(d.get("name"))[:300] or "Recept",
        "data": {k: v for k, v in data.items() if v not in (None, "", [])},
    }


def parse(page: str, url: str = "") -> dict[str, Any]:
    """{title, data} van het eerste recept op de pagina: JSON-LD, en anders microdata
    (itemprop); NoRecipe als er geen is."""
    for block in LD.findall(page):
        try:
            doc = json.loads(block.strip())
        except ValueError:
            continue
        for d in _walk(doc):
            if _is_recipe(d):
                return recipe_data(d, url)
    d = microdata(page)
    if d is not None and (d.get("recipeIngredient") or d.get("recipeInstructions")):
        return recipe_data(d, url)
    raise NoRecipe("Op deze pagina staat geen recept dat we kunnen lezen")


# --- microdata (itemscope itemtype=".../Recipe" met itemprop) ---------------------------------

_LISTS = {"recipeIngredient", "ingredients", "recipeInstructions", "tool", "keywords", "image"}
_VOID = {"img", "meta", "link", "br", "hr", "input", "source", "area", "base", "col", "wbr"}


class _Micro(HTMLParser):
    """Leest de velden van het eerste Recipe-blok. Een itemprop in een genest itemscope (bv. de
    auteur of NutritionInformation) telt niet voor het recept zelf, behalve de voeding."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.depth = 0  # diepte van tags binnen het recept (0 = nog niet gevonden)
        self.done = False
        self.scopes: list[tuple[int, str]] = []  # (diepte, soort) van geneste itemscopes
        self.props: dict[str, list[str]] = {}
        self.nutrition: dict[str, str] = {}
        self.open: list[tuple[int, str, list[str], bool]] = []  # (diepte, prop, tekst, voeding)

    def _add(self, prop: str, value: str, nut: bool) -> None:
        value = " ".join(html.unescape(value).split())
        if not value:
            return
        if nut:
            self.nutrition.setdefault(prop, value)
        else:
            self.props.setdefault(prop, []).append(value)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.done:
            return
        a = {k: (v or "") for k, v in attrs}
        if self.depth == 0:
            if "itemscope" in a and a.get("itemtype", "").rstrip("/").lower().endswith("recipe"):
                self.depth = 1
            return
        if tag not in _VOID:
            self.depth += 1
        nested = [s for s in self.scopes if s[0] < self.depth]
        kind = nested[-1][1] if nested else ""
        nut = kind == "nutrition"
        own = not nested or nut
        prop = a.get("itemprop", "")
        if prop and own:
            for p in prop.split():
                value = a.get("content") or (
                    a.get("src") or a.get("href") if tag in ("img", "link", "a") else ""
                )
                if tag in ("time", "meta") and a.get("datetime"):
                    value = a["datetime"]
                if value or tag in _VOID:
                    self._add(p, value, nut)
                elif "itemscope" not in a:
                    self.open.append((self.depth, p, [], nut))
        if "itemscope" in a and tag not in _VOID:
            self.scopes.append((self.depth, "nutrition" if prop == "nutrition" else "other"))

    def handle_endtag(self, tag: str) -> None:
        if self.done or self.depth == 0 or tag in _VOID:
            return
        while self.open and self.open[-1][0] >= self.depth:
            _, p, text, nut = self.open.pop()
            self._add(p, "".join(text), nut)
        while self.scopes and self.scopes[-1][0] >= self.depth:
            self.scopes.pop()
        self.depth -= 1
        if self.depth == 0:
            self.done = True

    def handle_data(self, data: str) -> None:
        for _, _, text, _ in self.open:
            text.append(data)


def microdata(page: str) -> dict[str, Any] | None:
    m = _Micro()
    try:
        m.feed(page)
        m.close()
    except Exception:  # noqa: BLE001 - kapotte HTML: dan geen microdata
        return None
    if not m.props:
        return None
    d: dict[str, Any] = {"@type": "Recipe"}
    for prop, values in m.props.items():
        d[prop] = values if prop in _LISTS else values[0]
    if m.nutrition:
        d["nutrition"] = m.nutrition
    return d


# --- naar schema.org (exporteren, zoals Nextcloud Cookbook het bewaart) -----------------------


def _iso(minutes: Any) -> str | None:
    try:
        m = int(minutes)
    except (TypeError, ValueError):
        return None
    if m <= 0:
        return None
    h, mm = divmod(m, 60)
    return f"PT{h}H{mm}M"


def to_schema(title: str, data: dict[str, Any], image: str = "") -> dict[str, Any]:
    """Een schema.org-Recipe (recipe.json van Nextcloud Cookbook) uit een recept."""
    prep, cook = data.get("voorbereiding_min"), data.get("bereiding_min")
    total = data.get("totaal_min") or ((prep or 0) + (cook or 0)) or None
    nutrition: dict[str, str] = {"@type": "NutritionInformation"}
    for line in data.get("voeding") or []:
        name, _, value = str(line).partition(":")
        key = NUTRITION_BACK.get(name.strip().lower())
        if key and value.strip():
            nutrition[key] = value.strip()
    out: dict[str, Any] = {
        "@context": "http://schema.org",
        "@type": "Recipe",
        "name": title,
        "description": data.get("notities") or "",
        "url": data.get("bron") or "",
        "image": image or data.get("foto_url") or "",
        "prepTime": _iso(prep),
        "cookTime": _iso(cook),
        "totalTime": _iso(total),
        "recipeCategory": data.get("categorie") or "",
        "keywords": ",".join(data.get("labels") or []),
        "recipeYield": data.get("porties") or 1,
        "tool": list(data.get("gereedschap") or []),
        "recipeIngredient": list(data.get("ingredienten") or []),
        "recipeInstructions": [s for s in str(data.get("stappen") or "").split("\n") if s.strip()],
        "nutrition": nutrition,
    }
    return {k: v for k, v in out.items() if v is not None}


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
