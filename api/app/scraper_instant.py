"""Snel scrapen zonder instellen (plugin webscraper, docs/webscraper.md), zoals Instant Data
Scraper en Web Data Harvester: plak een adres en je krijgt meteen een tabel.

- `find_tables`: de lijsten en tabellen op de pagina, de beste eerst. Een kandidaat is een groep
  elementen die zich herhaalt onder dezelfde ouder (dezelfde tag en klassen, minstens drie: een
  productkaart, een zoekresultaat, een advertentie) of de rijen van een echte <table> (minstens
  twee). Menu's, kopteksten, voetteksten en paginanummers tellen weinig mee. "Andere tabel
  proberen" is gewoon de volgende in de lijst.
- `columns_for`: de kolommen van zo'n groep: elke tekst, link (href) en afbeelding (src) in een
  rij, uitgelijnd over de rijen op hun pad (tag en klassen) binnen de rij. Komt hetzelfde pad
  vaker voor in een rij, dan krijgt elk zijn kolom (`:eq(1)`, ...). Bij een <table> komen de
  namen uit de kopregel. De selectors zijn gewone veld-selectors van een opdracht
  (`> div.info > a`), dus "Bewaren als opdracht" maakt er een opdracht van die hetzelfde doet.
- `find_next`: de link naar de volgende pagina (rel=next, een klasse of aria-label met next, de
  tekst Volgende/Next/›/», of de link na de huidige paginanummer), met een selector die op de
  volgende pagina's ook werkt.
- JSON: de lijsten met objecten (zoals de voorstellen van een opdracht), en een sleutel als
  next of links.next voor de volgende pagina.

Alleen de standaardbibliotheek, op de HTML-boom van app/websites_text.py en de selectors van
app/scraper_css.py.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag

from app import scraper_css as css
from app import scraper_extract as sx
from app import websites_text as wt

MAX_TABLES = 10
MAX_HTML = 6_000_000  # tekens HTML van de bladwijzer (fetch_page haalt hoogstens 5 MB op)
MAX_COLUMNS = sx.MAX_FIELDS
MAX_NEXT = 6
MAX_OCCURRENCES = 5  # hetzelfde pad hoogstens zo vaak per rij een eigen kolom
SAMPLE_ROWS = 200  # de kolommen komen uit de eerste zoveel rijen
CLASS = re.compile(r"^[A-Za-z_-][\w-]*$")
# Klassen die per rij of per bouw verschillen (css-1x2y3z, sc-abc12, item-17) of een toestand zijn
DYNAMIC = re.compile(
    r"^(css|sc|jsx|emotion|styled|svelte|astro|tw|ng)-|[0-9a-f]{6,}|\d{2,}$|[-_]\d+$|^\d|"
    r"__[A-Za-z0-9]{5,}$|^[A-Za-z]{1,3}\d[A-Za-z0-9]{3,}$",
    re.IGNORECASE,
)
STATE = {
    "active", "selected", "current", "odd", "even", "first", "last", "open", "show", "hidden",
    "visible", "disabled", "focus", "hover", "in", "fade", "loaded", "lazyloaded", "lazyload",
}  # fmt: skip
# Hulpklassen (Bootstrap, Tailwind): goed in een selector, maar geen naam voor een kolom
UTILITY = re.compile(
    r"^(pull|float|text|col|d|m[trblxy]?|p[trblxy]?|w|h|align|justify|flex|order|bg|border|"
    r"rounded|shadow|font|fw|fs|lh|gap|clearfix|img|hidden|visible|sr|small|lead|mt|mb)(-|$)",
    re.IGNORECASE,
)
NOISE = re.compile(
    r"(^|[-_\s])(nav|navbar|navigation|menu|menubar|footer|header|breadcrumbs?|pagination|"
    r"pager|paging|social|share|cookies?|consent|lang|language|skip|toolbar|tabs|sidebar)"
    r"([-_\s]|$)",
    re.IGNORECASE,
)
NOISE_TAGS = {"nav", "header", "footer", "aside", "form", "select", "datalist", "menu"}
NOT_ROW = sx.NOT_ITEM | {"option", "optgroup", "script", "style", "td", "th", "a", "span"}
NOT_CONTAINER = wt.SKIP | {"head", "select", "datalist", "svg", "math", "picture", "p"}
TAG_NAMES = {
    "a": "link", "img": "afbeelding", "h1": "titel", "h2": "titel", "h3": "titel", "h4": "titel",
    "h5": "titel", "h6": "titel", "p": "tekst", "span": "tekst", "div": "tekst", "li": "item",
    "time": "datum", "strong": "tekst", "b": "tekst", "em": "tekst", "small": "tekst",
    "td": "kolom", "th": "kolom", "dd": "waarde", "dt": "naam", "label": "label",
}  # fmt: skip
# Tags die zeggen wat er in staat, ook als het element zelf een link of span is
STRONG_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6", "time", "dt", "dd", "label"}
NEXT_WORDS = {
    "next", "next page", "next ›", "next »", "next >", "volgende", "volgende pagina", "volgende ›",
    "volgende »", "volgende >", "verder", "›", "»", ">", ">>", "→", "suivant", "page suivante",
    "weiter", "nächste", "nächste seite", "siguiente", "successivo", "avanti", "próxima",
    "seguinte", "następna", "next results", "more results", "older posts", "oudere berichten",
}  # fmt: skip
NEXT_HINT = re.compile(r"next|volgende|suivant|weiter|n[aä]chste|siguiente", re.IGNORECASE)
PREV_HINT = re.compile(r"prev|vorige|terug|back|précédent|zurück|anterior", re.IGNORECASE)
JSON_NEXT = ("next", "next_page", "nextPage", "next_url", "nextUrl", "nextPageUrl", "next_link")


@dataclass
class Column:
    name: str
    selector: str  # binnen de rij; leeg = de rij zelf
    attr: str = "text"  # text, href of src
    fill: int = 0  # in hoeveel rijen (van de steekproef) iets staat

    def public(self) -> dict[str, Any]:
        return {"name": self.name, "selector": self.selector, "attr": self.attr}


@dataclass
class Table:
    selector: str
    rows: list[wt.El]
    kind: str = "list"  # list of table
    score: float = 0.0
    columns: list[Column] = field(default_factory=list)
    sample: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "selector": self.selector,
            "count": len(self.rows),
            "columns": len(self.columns),
            "kind": self.kind,
            "sample": self.sample,
        }


def _norm(text: str) -> str:
    return " ".join(text.split())


def _text(el: wt.El) -> str:
    return _norm(wt.element_text([el]))


def kept_classes(el: wt.El) -> list[str]:
    """De klassen die op elke rij en bij elke bouw dezelfde zijn (geen hashes, nummers of
    toestanden), gesorteerd."""
    out = []
    for c in el.attrs.get("class", "").split():
        if CLASS.match(c) and not DYNAMIC.search(c) and c.lower() not in STATE and len(c) <= 40:
            out.append(c)
    return sorted(set(out))[:3]


def _step(el: wt.El) -> str:
    return el.tag + "".join(f".{c}" for c in kept_classes(el))


class Page:
    """Eén pagina om in te zoeken: de boom, de context van de selectors (de boom maar één keer
    tellen) en per (tag, id) en (tag, klasse) hoe vaak het voorkomt."""

    def __init__(self, root: wt.El):
        self.root = root
        self.ctx = css.Context(root)
        self.ids: Counter[tuple[str, str]] = Counter()
        self.classes: dict[tuple[str, str], int] = Counter()
        self.sigs: Counter[tuple[str, tuple[str, ...]]] = Counter()
        for el in wt.descendants(root):
            ident = el.attrs.get("id")
            if ident:
                self.ids[(el.tag, ident)] += 1
            for c in set(el.attrs.get("class", "").split()):
                self.classes[(el.tag, c)] += 1

    def select(self, selector: str) -> list[wt.El]:
        try:
            return css.select(self.root, selector, self.ctx)
        except css.SelectorError:
            return []

    def unique_id(self, el: wt.El) -> bool:
        return self.ids[(el.tag, el.attrs.get("id", ""))] == 1

    def unique_classes(self, el: wt.El, classes: list[str]) -> bool:
        """Kiest tag.klasse1.klasse2 alleen dit element? (snel als één klasse al uniek is)"""
        if not classes:
            return False
        if any(self.classes[(el.tag, c)] == 1 for c in classes):
            return True
        if min(self.classes[(el.tag, c)] for c in classes) > 50:
            return False
        return len(self.select(el.tag + "".join(f".{c}" for c in classes))) == 1


def _noisy(el: wt.El) -> bool:
    """Staat dit in een menu, een kop- of voettekst of iets dergelijks?"""
    node: wt.El | None = el
    while node is not None and node.tag not in ("body", "#document"):
        if node.tag in NOISE_TAGS:
            return True
        a = node.attrs
        label = f"{a.get('class', '')} {a.get('id', '')} {a.get('role', '')}"
        if NOISE.search(label):
            return True
        node = node.parent
    return False


def _noisy_menu(el: wt.El) -> bool:
    """Een hoofdmenu (nav of header) maar geen paginering."""
    node: wt.El | None = el
    while node is not None and node.tag not in ("body", "#document"):
        label = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}".lower()
        if "pag" in label:
            return False
        if node.tag in ("header", "footer") or "menu" in label:
            return True
        node = node.parent
    return False


def _own_text(el: wt.El) -> bool:
    return any(isinstance(c, str) and c.strip() for c in el.children)


# --- selectors die precies de rijen kiezen -------------------------------------------------------


def _container_selector(page: Page, el: wt.El) -> str:
    """Een korte selector die precies dit element kiest: een id, unieke klassen, of een pad met
    :nth-of-type vanaf het dichtstbijzijnde unieke element."""
    steps: list[str] = []
    node: wt.El | None = el
    for _ in range(12):
        if node is None or node.tag in ("#document",):
            break
        ident = node.attrs.get("id", "")
        if ident and CLASS.match(ident) and not DYNAMIC.search(ident) and page.unique_id(node):
            steps.append(f"{node.tag}#{ident}")
            return " > ".join(reversed(steps))
        simple = _step(node)
        if simple != node.tag and page.unique_classes(node, kept_classes(node)):
            steps.append(simple)
            return " > ".join(reversed(steps))
        if node.tag in ("body", "html"):
            steps.append(node.tag)
            return " > ".join(reversed(steps))
        parent = node.parent
        same = [c for c in (parent.children if parent else []) if isinstance(c, wt.El)]
        same = [c for c in same if c.tag == node.tag]
        if len(same) > 1:
            place = next(i for i, c in enumerate(same) if c is node) + 1
            steps.append(f"{simple}:nth-of-type({place})")
        else:
            steps.append(simple)
        node = parent
    return " > ".join(reversed(steps))


def row_selector(page: Page, rows: list[wt.El]) -> str:
    """Een selector die (zo goed als) precies deze rijen kiest; liefst met klassen, zodat hij op
    de volgende pagina's ook werkt. Tabelrijen krijgen :has(> td): de kopregel valt weg."""
    want = {id(r) for r in rows}
    first = rows[0]
    classes = set(kept_classes(first))
    for r in rows[1:]:
        classes &= set(kept_classes(r))
    base = first.tag + "".join(f".{c}" for c in sorted(classes))
    options = [base] if classes else []
    if first.parent is not None:
        options.append(f"{_container_selector(page, first.parent)} > {base}")
    if first.tag == "tr":
        options = [f"{o}:has(> td)" for o in options]
    for sel in options:
        got = {id(h) for h in page.select(sel)}
        if want <= got and len(got) <= max(len(want) + 1, int(len(want) * 1.1)):
            return sel
    return options[-1] if options else base


def _cells(row: wt.El, tag: str | None = None) -> list[wt.El]:
    return [
        c
        for c in row.children
        if isinstance(c, wt.El) and (c.tag == tag if tag else c.tag in ("td", "th"))
    ]


# --- de kandidaten ------------------------------------------------------------------------------


def _groups(root: wt.El) -> list[list[wt.El]]:
    """Groepen broers met dezelfde tag (en dezelfde vaste klassen), minstens drie; bij een tabel
    de rijen met cellen, minstens twee."""
    out: list[list[wt.El]] = []
    seen: set[tuple[int, ...]] = set()

    def add(members: list[wt.El]) -> None:
        key = tuple(id(m) for m in members)
        if key not in seen:
            seen.add(key)
            out.append(members)

    for el in wt.descendants(root):
        if el.tag in NOT_CONTAINER:
            continue
        kids = [c for c in el.children if isinstance(c, wt.El)]
        if len(kids) < 2:
            continue
        if el.tag in ("tbody", "table", "thead", "tfoot"):
            rows = [k for k in kids if k.tag == "tr" and _cells(k, "td")]
            if len(rows) >= 2:
                add(rows)
            continue
        by_tag: dict[str, list[wt.El]] = {}
        for k in kids:
            if k.tag not in NOT_ROW:
                by_tag.setdefault(k.tag, []).append(k)
        for members in by_tag.values():
            if len(members) < 2 or (len(members) == 2 and not all(map(_rich, members))):
                continue
            by_sig: dict[tuple[str, ...], list[wt.El]] = {}
            for m in members:
                by_sig.setdefault(tuple(kept_classes(m)), []).append(m)
            for group in by_sig.values():
                if len(group) >= 3 or (len(group) == 2 and all(map(_rich, group))):
                    add(group)
            if len(by_sig) > 1 and len(members) >= 3:
                add(members)
    return out


def _rich(el: wt.El) -> bool:
    """Een rijk element (een kaart): een link of afbeelding en nog minstens twee stukken tekst.
    Zo telt een paar ook als lijst (de laatste pagina met nog twee producten)."""
    inside = wt.descendants(el)
    media = any(d.tag == "img" or (d.tag == "a" and "href" in d.attrs) for d in inside)
    texts = sum(1 for d in inside if _own_text(d))
    return media and texts >= 2 and len(inside) >= 3


def _score(rows: list[wt.El], texts: list[str], columns: int) -> float:
    n = len(rows)
    filled = [t for t in texts if t]
    if not filled:
        return 0.0
    avg = sum(min(len(t), 300) for t in filled) / len(filled)
    sample = rows[:20]
    links = sum(1 for r in sample if r.tag == "a" or any(d.tag == "a" for d in wt.descendants(r)))
    imgs = sum(1 for r in sample if any(d.tag == "img" for d in wt.descendants(r)))
    score = math.pow(min(n, 200), 0.8) * (1 + min(avg, 300) / 40) * (1 + min(columns, 12) / 3)
    score *= 1 + 0.3 * links / len(sample) + 0.4 * imgs / len(sample)
    if _noisy(rows[0]):
        score *= 0.15
    if avg < 4:
        score *= 0.3
    if len(set(filled)) < max(2, len(filled) // 2):
        score *= 0.5
    if n == 2:
        score *= 0.7
    return score


def find_tables(page: Page, base: str, limit: int = MAX_TABLES) -> list[Table]:
    """De lijsten en tabellen op de pagina, de beste eerst (met hun kolommen)."""
    root = page.root
    rough: list[tuple[float, list[wt.El], list[str]]] = []
    for rows in _groups(root):
        texts = [_text(r) for r in rows[:SAMPLE_ROWS]]
        rough.append((_score(rows, texts, 3), rows, texts))
    rough.sort(key=lambda x: -x[0])
    tables: list[Table] = []
    signatures: set[tuple[str, ...]] = set()
    for _, rows, texts in rough[: limit * 3]:
        signature = tuple(texts[:50])
        if signature in signatures or not any(texts):
            continue
        signatures.add(signature)
        kind = "table" if rows[0].tag == "tr" else "list"
        columns = columns_for(rows, base)
        if not columns:
            continue
        table = Table(
            selector=row_selector(page, rows),
            rows=rows[: sx.MAX_ITEMS_PAGE],
            kind=kind,
            columns=columns,
            sample=next((t for t in texts if t), "")[:160],
        )
        table.score = _score(rows, texts, len(columns)) * (1.2 if kind == "table" else 1.0)
        tables.append(table)
    tables.sort(key=lambda t: -t.score)
    return tables[:limit]


def table_for(page: Page, selector: str, base: str) -> Table | None:
    """De rijen van een eigen selector, met de kolommen zoals bij het herkennen (None: niets)."""
    rows = page.select(selector)[: sx.MAX_ITEMS_PAGE]
    if not rows:
        return None
    texts = [_text(r) for r in rows[:SAMPLE_ROWS]]
    return Table(
        selector=selector,
        rows=rows,
        kind="table" if rows[0].tag == "tr" else "list",
        columns=columns_for(rows, base),
        sample=next((t for t in texts if t), "")[:160],
    )


# --- kolommen -----------------------------------------------------------------------------------


Allowed = set[tuple[str, str]] | None


def _shared(rows: list[wt.El]) -> Allowed:
    """De klassen (per tag) die in minstens de helft van de rijen voorkomen: een klasse die maar
    in één rij staat (card-1, item-17) hoort bij die rij en lijnt de kolommen niet uit."""
    if len(rows) < 2:
        return None
    counts: Counter[tuple[str, str]] = Counter()
    for row in rows:
        seen: set[tuple[str, str]] = set()
        for el in wt.descendants(row):
            for c in kept_classes(el):
                seen.add((el.tag, c))
        counts.update(seen)
    need = max(2, math.ceil(len(rows) / 2))
    return {k for k, n in counts.items() if n >= need}


def _step_in(el: wt.El, allowed: Allowed) -> str:
    classes = kept_classes(el)
    if allowed is not None:
        classes = [c for c in classes if (el.tag, c) in allowed]
    return el.tag + "".join(f".{c}" for c in classes)


def _walk(row: wt.El, allowed: Allowed = None) -> list[tuple[wt.El, tuple[str, ...]]]:
    """De rij en alles erin (zonder script en dergelijke) met het pad vanaf de rij."""
    out: list[tuple[wt.El, tuple[str, ...]]] = [(row, ())]
    stack: list[tuple[wt.El, tuple[str, ...]]] = [
        (c, (_step_in(c, allowed),)) for c in reversed(row.children) if isinstance(c, wt.El)
    ]
    while stack:
        el, path = stack.pop()
        if el.tag in wt.SKIP:
            continue
        out.append((el, path))
        if len(path) < 12:
            stack.extend(
                (c, (*path, _step_in(c, allowed)))
                for c in reversed(el.children)
                if isinstance(c, wt.El)
            )
    return out


def _features(el: wt.El) -> list[str]:
    out = []
    if _own_text(el) and el.tag not in ("option", "button", "select"):
        out.append("text")
    if el.tag == "a" and el.attrs.get("href", "").strip()[:1] not in ("", "#"):
        if not el.attrs["href"].strip().lower().startswith("javascript:"):
            out.append("href")
    if el.tag == "img":
        out.append("src")
    return out


def _meaningful(step: str) -> str:
    _, _, rest = step.partition(".")
    return next((c for c in rest.split(".") if c and not UTILITY.match(c)), "")


def _name(el: wt.El, attr: str, row: wt.El, allowed: Allowed) -> str:
    """Een naam voor de kolom: een klasse van het element, of van de ouder waarin het alleen
    staat (`h2.entry-title > a` heet "entry title"), anders iets naar de tag (titel, link,
    datum)."""
    node: wt.El | None = el
    cls = ""
    climbed: list[wt.El] = []
    for _ in range(3):
        if node is None:
            break
        climbed.append(node)
        cls = _meaningful(_step_in(node, allowed))
        parent = node.parent
        if cls or node is row or parent is None:
            break
        if sum(1 for c in parent.children if isinstance(c, wt.El)) != 1:
            break
        node = parent
    # Zonder klasse: de tag die het meest zegt (`h2 > a` is een titel, geen link)
    tag = next((n.tag for n in climbed if n.tag in STRONG_TAGS), el.tag)
    base = cls.strip("_-") if cls else TAG_NAMES.get(tag, tag)
    base = base.replace("_", " ").replace("-", " ").strip() or "tekst"
    if attr == "href":
        return base if base == "link" else f"{base} link"
    if attr == "src":
        return base if base == "afbeelding" else f"{base} afbeelding"
    return base


def _unique(names: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        name = name[:56]
        candidate, n = name, 1
        while candidate.lower() in seen:
            n += 1
            candidate = f"{name} {n}"
        seen.add(candidate.lower())
        out.append(candidate)
    return out


def _table_columns(rows: list[wt.El]) -> list[Column]:
    """De kolommen van tabelrijen: per cel, met de namen uit de kopregel; een link of
    afbeelding in een cel geeft een extra kolom."""
    table = rows[0].parent
    while table is not None and table.tag != "table":
        table = table.parent
    heads: list[str] = []
    if table is not None:
        for tr in (d for d in wt.descendants(table) if d.tag == "tr"):
            cells = _cells(tr)
            if cells and not _cells(tr, "td"):
                heads = [_text(c)[:50] for c in cells]
                break
    width = max(len(_cells(r)) for r in rows[:SAMPLE_ROWS])
    out: list[Column] = []
    names: list[str] = []
    for i in range(1, min(width, MAX_COLUMNS) + 1):
        head = heads[i - 1] if i - 1 < len(heads) and heads[i - 1] else f"kolom {i}"
        cells = [r for r in rows[:SAMPLE_ROWS] if len(_cells(r)) >= i]
        texts = sum(1 for r in cells if _text(_cells(r)[i - 1]))
        inside = [wt.descendants(_cells(r)[i - 1]) for r in cells]
        hrefs = sum(1 for ds in inside if any("href" in _features(d) for d in ds))
        imgs = sum(1 for ds in inside if any(d.tag == "img" for d in ds))
        sel = f"> :nth-child({i})"
        if texts:
            out.append(Column(head, sel, "text", texts))
            names.append(head)
        if hrefs:
            out.append(Column(f"{head} link", f"{sel} a", "href", hrefs))
            names.append(f"{head} link")
        if imgs:
            out.append(Column(f"{head} afbeelding", f"{sel} img", "src", imgs))
            names.append(f"{head} afbeelding")
    for col, name in zip(out, _unique(names), strict=True):
        col.name = _safe_name(name)
    return out


def _safe_name(name: str) -> str:
    name = _norm(name).lstrip("_") or "kolom"
    return name[:60]


def columns_for(rows: list[wt.El], base: str) -> list[Column]:
    """Alle teksten, links en afbeeldingen in de rijen, uitgelijnd op hun pad binnen de rij."""
    if rows and rows[0].tag == "tr" and _cells(rows[0]):
        return _table_columns(rows)
    order: dict[tuple[tuple[str, ...], str, int], int] = {}
    fill: Counter[tuple[tuple[str, ...], str, int]] = Counter()
    example: dict[tuple[tuple[str, ...], str, int], tuple[wt.El, wt.El]] = {}
    sample = rows[:SAMPLE_ROWS]
    allowed = _shared(sample)
    for row in sample:
        counts: Counter[tuple[tuple[str, ...], str]] = Counter()
        for el, path in _walk(row, allowed):
            for attr in _features(el):
                k = (path, attr)
                i = counts[k]
                counts[k] += 1
                if i >= MAX_OCCURRENCES:
                    continue
                key = (path, attr, i)
                value = _text(el) if attr == "text" else sx.html_value(el, attr, base)
                if not value:
                    continue
                order.setdefault(key, len(order))
                example.setdefault(key, (el, row))
                fill[key] += 1
    need = max(1, math.ceil(len(sample) * 0.1))
    keys = [k for k in order if fill[k] >= need]
    if len(keys) > MAX_COLUMNS:
        best = set(sorted(keys, key=lambda k: -fill[k])[:MAX_COLUMNS])
        keys = [k for k in keys if k in best]
    keys.sort(key=lambda k: order[k])
    names = _unique([_name(example[k][0], k[1], example[k][1], allowed) for k in keys])
    out = []
    for (path, attr, i), name in zip(keys, names, strict=True):
        selector = "> " + " > ".join(path) if path else ""
        if i:
            selector += f":eq({i})"
        out.append(Column(_safe_name(name), selector, attr, fill[(path, attr, i)]))
    return out


def fields_of(columns: list[Column] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    """De kolommen als velden van een opdracht (de eerste link is de sleutel)."""
    out = []
    key_done = False
    for c in columns:
        d = c.public() if isinstance(c, Column) else dict(c)
        key = d.get("attr") == "href" and not key_done
        key_done = key_done or key
        out.append(
            {
                "name": d["name"],
                "selector": d.get("selector", ""),
                "attr": d.get("attr", "text"),
                "regex": "",
                "all": False,
                "key": key,
            }
        )
    return out


def rows_of(table: Table, base: str) -> list[dict[str, Any]]:
    fields = sx.clean_fields(fields_of(table.columns), "html")
    out = []
    for row in table.rows:
        data = sx.fields_html(row, fields, base)
        if not sx.is_empty(data):
            out.append(data)
    return out


# --- de volgende pagina -------------------------------------------------------------------------


def _same(a: str, b: str) -> bool:
    return urldefrag(a)[0].rstrip("/") == urldefrag(b)[0].rstrip("/")


def find_next(page: Page, base: str, current: str) -> list[dict[str, str]]:
    """De link naar de volgende pagina: [{selector, url, text}], de waarschijnlijkste eerst."""
    root = page.root
    found: list[dict[str, str]] = []

    def offer(selector: str, el: wt.El | None = None) -> None:
        hits = page.select(selector)
        if not hits or (el is not None and hits[0] is not el):
            return
        target = hits[0]
        url = sx.html_value(target, "href", base)
        if not url or not url.startswith(("http://", "https://")) or _same(url, current):
            return
        if any(_same(url, f["url"]) for f in found) or len(found) >= MAX_NEXT:
            return
        text = _text(target) or target.attrs.get("aria-label", "") or target.attrs.get("title", "")
        found.append({"selector": selector, "url": url, "text": text[:80]})

    offer("link[rel~=next]")
    offer("a[rel~=next]")
    links = [d for d in wt.descendants(root) if d.tag == "a" and "href" in d.attrs]
    for a in links:
        label = a.attrs.get("aria-label", "") or a.attrs.get("title", "")
        cls = " ".join(kept_classes(a))
        parent = a.parent
        pcls = " ".join(kept_classes(parent)) if parent is not None else ""
        if PREV_HINT.search(f"{cls} {label} {pcls}"):
            continue
        if NEXT_HINT.search(cls):
            word = next(c for c in kept_classes(a) if NEXT_HINT.search(c))
            offer(f"a.{word}", a)
        elif label and NEXT_HINT.search(label) and '"' not in label:
            offer(f'a[aria-label="{label}"]', a)
        elif parent is not None and NEXT_HINT.search(pcls):
            word = next(c for c in kept_classes(parent) if NEXT_HINT.search(c))
            offer(f"{parent.tag}.{word} > a", a)
    for a in links:
        text = _text(a)
        if text.lower() in NEXT_WORDS and '"' not in text:
            offer(f'a:contains("{text}")', a)
    # De link na het huidige paginanummer
    for el in wt.descendants(root):
        classes = el.attrs.get("class", "").split()
        aria = el.attrs.get("aria-current") == "page"
        if not (aria or "active" in classes or "current" in classes):
            continue
        if not re.fullmatch(r"\d{1,4}", _text(el)) or _noisy_menu(el):
            continue
        mark = '[aria-current="page"]' if aria else ".active" if "active" in classes else ".current"
        if el.tag == "a":
            offer(f"a{mark} + a", None)
        offer(f"{el.tag}{mark} + {el.tag} > a", None)
        offer(f"{el.tag}{mark} + a", None)
        if el.parent is not None and el.parent.tag == "li":
            offer(f"li:has(> {el.tag}{mark}) + li > a", None)
        break
    return found


# --- JSON ---------------------------------------------------------------------------------------


def json_tables(data: Any) -> list[dict[str, Any]]:
    """De lijsten met objecten in een JSON-antwoord: [{selector (pad), count, sample}]."""
    out = []
    for s in sx.suggest_json(data, limit=MAX_TABLES):
        out.append({**s, "columns": len(s["sample"].split(", ")) if s["sample"] else 0,
                    "kind": "json"})  # fmt: skip
    return out


def json_columns(data: Any, path: str) -> list[Column]:
    found = sx.json_path(data, path)
    if len(found) == 1 and isinstance(found[0], list):
        found = found[0]
    first = next((v for v in found if isinstance(v, dict)), None)
    if first is None:
        return []
    return [Column(f["name"], f["selector"], "text") for f in sx.suggest_json_fields(first)]


def json_next(data: Any) -> str:
    """Het pad naar het adres van de volgende pagina (next, links.next, ...), of leeg."""
    if not isinstance(data, dict):
        return ""
    for key in JSON_NEXT:
        if isinstance(data.get(key), str) and data[key]:
            return key
    for holder in ("links", "paging", "pagination", "meta", "_links"):
        inner = data.get(holder)
        if isinstance(inner, dict):
            for key in JSON_NEXT:
                value = inner.get(key)
                if isinstance(value, str) and value:
                    return f"{holder}.{key}"
                if isinstance(value, dict) and isinstance(value.get("href"), str):
                    return f"{holder}.{key}.href"
    return ""
