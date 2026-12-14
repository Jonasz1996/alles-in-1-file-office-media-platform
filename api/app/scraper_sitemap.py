"""Sitemaps zoals WebScraper.io (plugin webscraper, docs/webscraper.md): eigen regels met
selectors in een boom, links volgen en paginering.

Een opdracht met `source = "sitemap"` bewaart de selectors van WebScraper.io in `fields` en de
start-adressen in `urls` (met een reeks zoals `[1-10]`, `[001-100]` of `[0-100:10]`). Zo gaat
een sitemap uit WebScraper.io ongewijzigd heen en terug (`_id`, `startUrl`, `selectors`).

Zoals WebScraper.io (de versie die open bron was, nagebouwd, niet overgenomen):
- Elke selector heeft ouders (`parentSelectors`, `_root` = de pagina). Een selector zonder
  "meerdere" (`multiple`) geeft gemeenschappelijke gegevens die bij elk record komen; elke
  selector met "meerdere" maakt zijn eigen records (naast elkaar staande lijsten worden niet
  per rij gekoppeld). Een element-selector zoekt zijn kinderen binnen elk gevonden element.
- Een link met kinderen opent de pagina erachter; de kinderen werken daar, en wat de link al
  had (en wat erboven stond) komt bij elk record van die pagina. Elk adres één keer per run.
- Paginering: een SelectorPagination zoekt de volgende pagina's (ook op die pagina's zelf) en
  zijn kinderen werken op de eerste pagina en op elke gevonden pagina. Het oude recept (een
  link-selector met zichzelf als ouder) werkt ook.
- SelectorSitemapXmlLink haalt de adressen uit sitemap.xml (ook een index, of via robots.txt).
- Er draait geen browser: klikken en scrollen kunnen niet. ElementClick en ElementScroll werken
  als een gewone element-selector op wat er al op de pagina staat, een popup-link volgt de
  href (of een adres in onclick/data-href) en `delay` wordt bewaard maar niet gebruikt.

Records hebben de kolommen van WebScraper.io: `id` (tekst, attribuut, HTML), `id` en `id-href`
(link), `id-src` (afbeelding), de kolomnamen van een tabel, en een groep als JSON-tekst.
"""

from __future__ import annotations

import asyncio
import html as htmllib
import json
import re
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag, urlsplit

from app import scraper_css as css
from app import scraper_extract as sx
from app import websites_text as wt

ROOT = "_root"
MAX_SELECTORS = 100
MAX_START_URLS = 500  # start-adressen in een sitemap (een gewone opdracht: 20)
MAX_START = 5000  # start-adressen na het uitvouwen van de reeksen
MAX_PAGES = 1000  # pagina's per run
DEFAULT_PAGES = 100
MAX_RECORDS = 5000  # zoals scraper.MAX_ITEMS_RUN
MAX_XML_FILES = 20
MAX_XML_URLS = 20000
MAX_ID = 60
MAX_COLUMNS = 60  # kolommen van een tabel-selector

ELEMENTS = ("SelectorElement", "SelectorElementScroll", "SelectorElementClick")
LINKS = ("SelectorLink", "SelectorPopupLink")
TYPES = (
    "SelectorText",
    "SelectorLink",
    "SelectorPopupLink",
    "SelectorImage",
    "SelectorElementAttribute",
    "SelectorHTML",
    "SelectorGroup",
    "SelectorTable",
    *ELEMENTS,
    "SelectorPagination",
    "SelectorSitemapXmlLink",
)
# Wat er op de server niet kan (geen browser): de editor zegt het erbij
NO_BROWSER = ("SelectorElementScroll", "SelectorElementClick", "SelectorPopupLink")
# Bestanden die geen pagina zijn (zoals WebScraper.io: die gaan niet in de wachtrij)
SKIP_FILES = re.compile(
    r"\.(?:doc|docx|pdf|ppt|pptx|odt|xls|xlsx|zip|rar|7z|gz|jpg|jpeg|png|gif|webp|mp4|mp3)$", re.I
)
RANGE = re.compile(r"^(.*?)\[(\d+)-(\d+)(?::(\d+))?\](.*)$")
URL_IN = re.compile(r"""(?:https?://|/)[^\s"'<>()]+|[\w./-]+\?[^\s"'<>()]+""")
LOC = re.compile(r"<loc>\s*(.*?)\s*</loc>", re.I | re.S)
URL_BLOCK = re.compile(r"<url>(.*?)</url>", re.I | re.S)
PRIORITY = re.compile(r"<priority>\s*([\d.]+)\s*</priority>", re.I)
ROBOTS_SITEMAP = re.compile(r"^\s*sitemap:\s*(\S+)", re.I | re.M)

# Wat we van een selector bewaren (de rest laat WebScraper.io op zijn standaard)
KEYS = (
    "id", "type", "parentSelectors", "selector", "multiple", "regex", "delay",
    "extractAttribute", "columns", "tableDataRowSelector", "tableHeaderRowSelector",
    "paginationType", "clickElementSelector", "clickType", "discardInitialElements",
    "clickElementUniquenessType", "sitemapXmlUrls", "sitemapXmlUrlRegex",
    "sitemapXmlMinimumPriority", "key",
)  # fmt: skip


class SitemapError(sx.SpecError):
    """Een sitemap die niet klopt: code (sitemap, selectors, selector_id, selector_type,
    selector_parent, selector_cycle, selector, regex, regex_slow, table) en de selector."""


@dataclass
class Sel:
    id: str
    type: str
    parents: list[str]
    selector: str = ""
    multiple: bool = False
    key: bool = False
    query: css.Query | None = None
    rx: re.Pattern[str] | None = None
    attr: str = ""
    columns: list[dict[str, Any]] = field(default_factory=list)
    row_query: css.Query | None = None
    head_query: css.Query | None = None
    pagination: str = "auto"
    xml_urls: list[str] = field(default_factory=list)
    xml_rx: re.Pattern[str] | None = None
    xml_priority: float = 0.0
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_element(self) -> bool:
        return self.type in ELEMENTS

    @property
    def is_link(self) -> bool:
        return self.type in LINKS

    @property
    def is_pagination(self) -> bool:
        return self.type == "SelectorPagination"

    @property
    def is_xml(self) -> bool:
        return self.type == "SelectorSitemapXmlLink"

    @property
    def can_have_children(self) -> bool:
        return self.is_element or self.is_link or self.is_pagination or self.is_xml

    def multi_records(self) -> bool:
        """Geeft deze selector zelf meer dan één record? (een tabel en een paginering: altijd,
        een groep: nooit)"""
        if self.type == "SelectorTable" or self.is_pagination:
            return True
        if self.type == "SelectorGroup":
            return False
        return self.multiple

    def columns_out(self) -> list[str]:
        if self.type == "SelectorImage":
            return [f"{self.id}-src"]
        if self.is_link or self.is_xml:
            return [self.id, f"{self.id}-href"]
        if self.type == "SelectorTable":
            return [str(c["name"]) for c in self.columns if c.get("extract", True)]
        if self.is_element or self.is_pagination:
            return []
        return [self.id]


@dataclass
class Sitemap:
    selectors: list[Sel]
    by_id: dict[str, Sel]

    def children(self, parent: str, among: list[Sel] | None = None) -> list[Sel]:
        return [s for s in (self.selectors if among is None else among) if parent in s.parents]

    def descendants(self, parent: str, among: list[Sel] | None = None) -> list[Sel]:
        """Alle selectors onder parent (ook dieper), elk één keer (ook bij een kring)."""
        out: list[Sel] = []

        def walk(pid: str) -> None:
            for s in self.children(pid, among):
                if s not in out:
                    out.append(s)
                    walk(s.id)

        walk(parent)
        return out


# --- nakijken ------------------------------------------------------------------------------------


def _text(value: Any, limit: int = sx.MAX_SELECTOR) -> str:
    return str(value if value is not None else "").strip()[:limit]


def _bool(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "ja")
    return bool(value)


def _query(text: str, about: str) -> css.Query | None:
    if len(text) > sx.MAX_SELECTOR:
        raise SitemapError("selector", about)
    try:
        return css.compile_query(text)
    except css.SelectorError as e:
        raise SitemapError("selector", about) from e


def _regex(text: str, about: str) -> re.Pattern[str] | None:
    try:
        return sx.compile_regex(text, about)
    except sx.SpecError as e:
        raise SitemapError(e.code, about) from None


def clean(raw: Any) -> Sitemap:
    """De selectors nakijken en compileren (SitemapError)."""
    if not isinstance(raw, list) or not raw:
        raise SitemapError("selectors")
    if len(raw) > MAX_SELECTORS:
        raise SitemapError("selectors")
    sels: list[Sel] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise SitemapError("selectors")
        sid = _text(entry.get("id"), 200)
        if not sid or len(sid) > MAX_ID or sid == ROOT or sid.startswith("_") or "\x00" in sid:
            raise SitemapError("selector_id", sid[:MAX_ID])
        if any(s.id == sid for s in sels):
            raise SitemapError("selector_id", sid)
        kind = _text(entry.get("type"), 60)
        if kind not in TYPES:
            raise SitemapError("selector_type", sid)
        parents = entry.get("parentSelectors") or [ROOT]
        if isinstance(parents, str):
            parents = [parents]
        if not isinstance(parents, list):
            raise SitemapError("selector_parent", sid)
        parents = list(dict.fromkeys(_text(p, 200) for p in parents if _text(p, 200)))
        sel = Sel(
            id=sid,
            type=kind,
            parents=parents or [ROOT],
            selector=_text(entry.get("selector")),
            multiple=_bool(entry.get("multiple", False)),
            key=_bool(entry.get("key", False)),
        )
        sel.query = _query(sel.selector, sid)
        if sel.query is None and not sel.is_xml:
            raise SitemapError("selector", sid)
        if kind in ("SelectorText", "SelectorHTML"):
            sel.rx = _regex(_text(entry.get("regex"), sx.MAX_REGEX + 1), sid)
        if kind in ("SelectorElementAttribute", "SelectorGroup"):
            sel.attr = _text(entry.get("extractAttribute"), 80)
            if sel.attr and not sx.ATTR_NAME.match(sel.attr):
                raise SitemapError("selector", sid)
            if kind == "SelectorElementAttribute" and not sel.attr:
                raise SitemapError("selector", sid)
        if kind == "SelectorTable":
            _table(sel, entry)
        if sel.is_pagination:
            sel.pagination = _text(entry.get("paginationType"), 60) or "auto"
        if sel.is_xml:
            urls = entry.get("sitemapXmlUrls") or []
            if isinstance(urls, str):
                urls = [urls]
            sel.xml_urls = [u for u in (_text(x, 2000) for x in urls) if u][:MAX_XML_FILES]
            if any(not re.match(r"^https?://\S+$", u, re.I) for u in sel.xml_urls):
                raise SitemapError("selector", sid)
            sel.xml_rx = _regex(_text(entry.get("sitemapXmlUrlRegex"), sx.MAX_REGEX + 1), sid)
            try:
                sel.xml_priority = float(entry.get("sitemapXmlMinimumPriority") or 0)
            except (TypeError, ValueError):
                raise SitemapError("selector", sid) from None
        sel.raw = _stored(entry, sel)
        sels.append(sel)
    sm = Sitemap(sels, {s.id: s for s in sels})
    for s in sels:
        for p in s.parents:
            if p != ROOT and p not in sm.by_id:
                raise SitemapError("selector_parent", s.id)
            if p != ROOT and not sm.by_id[p].can_have_children:
                raise SitemapError("selector_parent", s.id)
    _no_local_cycle(sm)
    names: set[str] = set()
    for s in sels:
        for name in s.columns_out():
            if name.lower() in names:
                raise SitemapError("selector_id", name)
            names.add(name.lower())
    return sm


def _table(sel: Sel, entry: dict[str, Any]) -> None:
    sel.row_query = _query(_text(entry.get("tableDataRowSelector")) or "tbody tr", sel.id)
    head = _text(entry.get("tableHeaderRowSelector"))
    sel.head_query = _query(head, sel.id) if head else None
    columns = entry.get("columns") or []
    if not isinstance(columns, list) or len(columns) > MAX_COLUMNS:
        raise SitemapError("table", sel.id)
    out = []
    for c in columns:
        if not isinstance(c, dict):
            raise SitemapError("table", sel.id)
        header = _text(c.get("header"), 200)
        name = _text(c.get("name"), MAX_ID) or header[:MAX_ID]
        if not name or name.startswith("_"):
            raise SitemapError("table", sel.id)
        out.append({"header": header, "name": name, "extract": _bool(c.get("extract", True))})
    sel.columns = out


def _stored(entry: dict[str, Any], sel: Sel) -> dict[str, Any]:
    """De selector zoals hij bewaard en geëxporteerd wordt (de bekende sleutels)."""
    out: dict[str, Any] = {
        "id": sel.id,
        "type": sel.type,
        "parentSelectors": sel.parents,
        "selector": sel.selector,
        "multiple": sel.multiple,
    }
    for k in KEYS:
        if k in out or k not in entry:
            continue
        v = entry[k]
        if k == "columns":
            out[k] = sel.columns
        elif k == "key":
            if sel.key:
                out[k] = True
        elif isinstance(v, str | int | float | bool) or v is None:
            out[k] = v if not isinstance(v, str) else v[: sx.MAX_SELECTOR]
        elif isinstance(v, list) and all(isinstance(x, str | int | float) for x in v):
            out[k] = v[:MAX_XML_FILES]
    if sel.type == "SelectorTable":
        out["columns"] = sel.columns
    return out


def _no_local_cycle(sm: Sitemap) -> None:
    """Een element-selector mag niet (via andere element-selectors) onder zichzelf staan: dat
    zou eindeloos binnen dezelfde pagina zoeken. Via een link mag het wel (een nieuwe pagina, elk
    adres één keer)."""
    for start in sm.selectors:
        if not start.is_element:
            continue
        seen: set[str] = set()
        todo = [c for c in sm.children(start.id) if c.is_element]
        while todo:
            s = todo.pop()
            if s.id == start.id:
                raise SitemapError("selector_cycle", start.id)
            if s.id in seen:
                continue
            seen.add(s.id)
            todo.extend(c for c in sm.children(s.id) if c.is_element)


def columns(raw: Any) -> list[str]:
    """De kolommen van een (bewaarde) sitemap, in de volgorde van de selectors."""
    out: list[str] = []
    try:
        sm = clean(raw)
    except sx.SpecError:
        return out
    for s in sm.selectors:
        out.extend(n for n in s.columns_out() if n not in out)
    return out


def key_columns(sm: Sitemap) -> list[str]:
    """Wat zegt dat een record hetzelfde is: de kolommen van de selectors met "sleutel", anders
    de href van de eerste link (de pagina van het item), anders alles (leeg)."""
    marked = [n for s in sm.selectors if s.key for n in s.columns_out()]
    if marked:
        return marked
    first = next((s for s in sm.selectors if s.is_link and not _paginates(sm, s)), None)
    return [f"{first.id}-href"] if first else []


def _paginates(sm: Sitemap, s: Sel) -> bool:
    """Een link die zichzelf als ouder heeft: het oude recept voor paginering."""
    return s.id in s.parents


def item_key(data: dict[str, Any], keys: list[str]) -> str:
    fields = [sx.Field(name=k, key=True) for k in keys]
    return sx.item_key(data, fields)


def stored(sm: Sitemap) -> list[dict[str, Any]]:
    return [s.raw for s in sm.selectors]


# --- start-adressen ------------------------------------------------------------------------------


def expand(url: str, limit: int = MAX_START) -> list[str]:
    """Een reeks in het adres uitvouwen zoals WebScraper.io: [1-3] → 1, 2, 3; [001-100] met nullen
    vooraan (begin en einde even lang); [0-100:10] in stappen van 10."""
    m = RANGE.match(url)
    if not m:
        return [url]
    head, a, b, step, tail = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
    start, end, by = int(a), int(b), max(1, int(step or 1))
    pad = len(a) if len(a) == len(b) else 0
    out = []
    for n in range(start, end + 1, by):
        out.append(f"{head}{str(n).zfill(pad) if pad else n}{tail}")
        if len(out) >= limit:
            break
    return out


def start_urls(urls: list[str]) -> list[str]:
    out: list[str] = []
    for u in urls:
        for x in expand(u, MAX_START - len(out)):
            if x not in out:
                out.append(x)
        if len(out) >= MAX_START:
            break
    return out


# --- uithalen op één pagina ----------------------------------------------------------------------


@dataclass
class Page:
    root: wt.El
    url: str
    ctx: css.Context | None = None

    def __post_init__(self) -> None:
        self.ctx = css.Context(self.root)

    def select(self, q: css.Query | None, el: wt.El) -> list[wt.El]:
        if q is None:
            return [el]
        return q.select(el, self.ctx if el is self.root else None)


def _norm(url: str) -> str:
    return urldefrag(url)[0]


def _clip(text: str | None) -> str:
    return (text or "")[: sx.MAX_VALUE]


def _text_of(el: wt.El) -> str:
    return " ".join(wt.element_text([el]).split())


def _rx(rx: re.Pattern[str] | None, text: str) -> str | None:
    """Zoals WebScraper.io: wat de regex vindt (heel de overeenkomst), of niets."""
    if rx is None:
        return text
    m = rx.search(text)
    return m.group(0) if m else None


def inner_html(el: wt.El) -> str:
    return "".join(
        htmllib.escape(c, quote=False) if isinstance(c, str) else sx.to_html(c) for c in el.children
    )[: sx.MAX_HTML]


def _href(el: wt.El, base: str) -> str:
    """Het adres van een link: href (ook van een link erin), anders data-href/data-url of een
    adres in onclick (een popup-link)."""
    link = sx.html_value(el, "href", base)
    if link:
        return link
    for name in ("data-href", "data-url", "data-link"):
        if el.attrs.get(name):
            return sx.absolute(base, el.attrs[name])
    m = URL_IN.search(el.attrs.get("onclick", ""))
    return sx.absolute(base, m.group(0)) if m else ""


def _page_link(sel: Sel, el: wt.El, base: str) -> str:
    """Waar een paginering-element naartoe gaat, volgens paginationType."""
    kind = sel.pagination.lower()
    if "attribute" in kind:
        name = sel.raw.get("extractAttribute") or "data-href"
        return sx.absolute(base, el.attrs.get(str(name), ""))
    if "text" in kind:
        return sx.absolute(base, _text_of(el))
    if "script" in kind:
        for value in (el.attrs.get("href", ""), el.attrs.get("onclick", "")):
            m = URL_IN.search(value.removeprefix("javascript:"))
            if m:
                return sx.absolute(base, m.group(0))
        return ""
    return _href(el, base)


def _none(sel: Sel) -> dict[str, Any]:
    return {n: None for n in sel.columns_out()}


def selector_data(sel: Sel, el: wt.El, page: Page) -> list[Any]:
    """Wat één selector vindt binnen el: elementen (een element-selector) of records."""
    found = page.select(sel.query, el)
    if sel.is_element:
        return found if sel.multiple else found[:1]
    if sel.is_pagination:
        return _pages(sel, found, page)
    if sel.type == "SelectorTable":
        return _table_rows(sel, found if sel.multiple else found[:1], page)
    if sel.type == "SelectorGroup":
        items = []
        for e in found:
            item: dict[str, Any] = {sel.id: _text_of(e)}
            if sel.attr:
                item[f"{sel.id}-{sel.attr}"] = e.attrs.get(sel.attr.lower())
            items.append(item)
        return [{sel.id: json.dumps(items, ensure_ascii=False)[: sx.MAX_VALUE] if items else None}]
    if not sel.multiple:
        found = found[:1]
        if not found:
            return [_none(sel)]
    out: list[dict[str, Any]] = []
    for e in found:
        if sel.type == "SelectorText":
            out.append({sel.id: _clip(_rx(sel.rx, _text_of(e)))})
        elif sel.type == "SelectorHTML":
            out.append({sel.id: _clip(_rx(sel.rx, inner_html(e)))})
        elif sel.type == "SelectorImage":
            out.append({f"{sel.id}-src": sx.html_value(e, "src", page.url) or None})
        elif sel.type == "SelectorElementAttribute":
            out.append({sel.id: _clip(e.attrs.get(sel.attr.lower()))})
        elif sel.is_link:
            href = _href(e, page.url)
            record: dict[str, Any] = {sel.id: _clip(_text_of(e)), f"{sel.id}-href": href or None}
            if href:
                record["_follow"], record["_followSelectorId"] = href, sel.id
            out.append(record)
    return out


def _pages(sel: Sel, found: list[wt.El], page: Page) -> list[dict[str, Any]]:
    """Een paginering als records zonder kolommen: de pagina zelf (`_here`: zijn kinderen werken
    meteen hier) en elke andere pagina die hij vindt (die gaan in de wachtrij)."""
    out: list[dict[str, Any]] = [{"_follow": page.url, "_followSelectorId": sel.id, "_here": True}]
    seen = {_norm(page.url)}
    for e in found:
        target = _page_link(sel, e, page.url)
        if target.startswith(("http://", "https://")) and _norm(target) not in seen:
            seen.add(_norm(target))
            out.append({"_follow": target, "_followSelectorId": sel.id})
    return out


def _cells(row: wt.El) -> list[wt.El]:
    return [c for c in row.children if isinstance(c, wt.El) and c.tag in ("td", "th")]


def _table_parts(sel: Sel, table: wt.El) -> tuple[wt.El | None, list[wt.El]]:
    """De kopregel en de rijen van een tabel: volgens de selectors, anders de eerste rij als kop
    en de rest als rijen."""
    head_row = None
    if sel.head_query is not None:
        hits = sel.head_query.select(table)
        head_row = hits[0] if hits else None
    rows = sel.row_query.select(table) if sel.row_query is not None else []
    all_rows = [d for d in wt.descendants(table) if d.tag == "tr"]
    if head_row is None and all_rows:
        head_row = all_rows[0]
    if not rows:  # bv. geen tbody: dan elke rij behalve de kop
        rows = all_rows
    return head_row, [r for r in rows if r is not head_row]


def table_headers(sel: Sel, table: wt.El) -> list[str]:
    """De koppen van een tabel (voor de editor: de kolommen voorstellen)."""
    head_row, _ = _table_parts(sel, table)
    if head_row is None:
        return []
    return [_text_of(c)[:200] for c in _cells(head_row)][:MAX_COLUMNS]


def _table_rows(sel: Sel, tables: list[wt.El], page: Page) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for table in tables:
        head_row, rows = _table_parts(sel, table)
        heads: dict[str, int] = {}
        if head_row is not None:
            for i, c in enumerate(_cells(head_row)):
                heads.setdefault(_text_of(c), i)
        for row in rows:
            cells = _cells(row)
            record: dict[str, Any] = {}
            for col in sel.columns:
                if not col.get("extract", True):
                    continue
                i = heads.get(str(col["header"]))
                record[str(col["name"])] = (
                    _clip(_text_of(cells[i])) if i is not None and i < len(cells) else None
                )
            out.append(record)
    return out


class Extractor:
    """WebScraper.io's DataExtractor: de records onder één ouder-selector op een pagina."""

    def __init__(self, sm: Sitemap, page: Page):
        self.sm = sm
        self.page = page
        # sitemap.xml doet de crawler (één keer per run); een paginering is een link naar pagina's
        self.sels = [s for s in sm.selectors if not s.is_xml]

    def data(self, parent: str, el: wt.El | None = None) -> list[dict[str, Any]]:
        el = self.page.root if el is None else el
        out: list[dict[str, Any]] = []
        for tree in self._trees(parent, []):
            out.extend(self._tree_data(tree, parent, el, {}))
        return out

    # Welke selectors samen een boom vormen
    def _common(self, sel: Sel, seen: frozenset[str] = frozenset()) -> bool:
        if sel.multi_records():
            return False
        if sel.is_link and self.sm.children(sel.id, self.sels):
            return False
        if sel.id in seen:
            return True
        for child in self.sm.descendants(sel.id, self.sels):
            if not self._common(child, seen | {sel.id}):
                return False
        return True

    def _common_to(self, parent: str) -> list[Sel]:
        out: list[Sel] = []
        for sel in self.sm.children(parent, self.sels):
            if self._common(sel):
                if sel not in out:
                    out.append(sel)
                for d in self.sm.descendants(sel.id, self.sels):
                    if d not in out:
                        out.append(d)
        return out

    def _trees(self, parent: str, inherited: list[Sel], depth: int = 0) -> list[list[Sel]]:
        common = inherited + [s for s in self._common_to(parent) if s not in inherited]
        trees: list[list[Sel]] = []
        for sel in self.sm.children(parent, self.sels):
            if self._common(sel):
                continue
            if not sel.is_element or depth > 20:
                trees.append([*common, sel])
            else:
                trees.extend(self._trees(sel.id, [*common, sel], depth + 1))
        return trees or [common]

    # De gegevens van één boom
    def _multi(self, tree: list[Sel], sel: Sel) -> bool:
        return sel.multi_records() or any(
            d.multi_records() for d in self.sm.descendants(sel.id, tree)
        )

    def _tree_common(self, tree: list[Sel], parent: str, el: wt.El) -> dict[str, Any]:
        data: dict[str, Any] = {}
        for sel in self.sm.children(parent, tree):
            if self._multi(tree, sel):
                continue
            found = selector_data(sel, el, self.page)
            if sel.is_element:
                if found:
                    data.update(self._tree_common(tree, sel.id, found[0]))
            elif found:
                data.update(found[0])
        return data

    def _tree_data(
        self, tree: list[Sel], parent: str, el: wt.El, common: dict[str, Any], depth: int = 0
    ) -> list[dict[str, Any]]:
        common = {**common, **self._tree_common(tree, parent, el)}
        out: list[dict[str, Any]] = []
        for sel in self.sm.children(parent, tree):
            if not self._multi(tree, sel):
                continue
            found = selector_data(sel, el, self.page)
            if not sel.is_element:
                out.extend({**record, **common} for record in found)
            elif depth < 20:
                for child in found:
                    out.extend(self._tree_data(tree, sel.id, child, dict(common), depth + 1))
            if len(out) > MAX_RECORDS:
                break
        if not out:
            return [common] if common else []
        return out


# --- de crawler ----------------------------------------------------------------------------------


@dataclass
class Task:
    url: str
    parent: str
    base: dict[str, Any] = field(default_factory=dict)


@dataclass
class Result:
    records: list[tuple[dict[str, Any], str]] = field(default_factory=list)
    pages: int = 0
    errors: list[str] = field(default_factory=list)
    full: bool = False
    links: list[dict[str, str]] = field(default_factory=list)  # voor het voorbeeld


Fetch = Callable[[str], Awaitable[tuple[str, str]]]  # adres → (tekst, adres na doorverwijzing)


def _record(record: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    """Een record met wat erboven stond (base vult alleen aan), zonder de interne sleutels (geen
    selector of kolom begint met _)."""
    out = {k: v for k, v in record.items() if not k.startswith("_")}
    for k, v in base.items():
        out.setdefault(k, v)
    return {k: "" if v is None else v for k, v in out.items()}


def process(
    sm: Sitemap, task: Task, text: str, url: str
) -> tuple[list[dict[str, Any]], list[Task], list[Sel]]:
    """Eén pagina: de records die blijven, de nieuwe taken (links met kinderen, paginering) en
    de sitemap.xml-selectors die hier aan de beurt zijn.

    Een paginering vindt ook de pagina zelf: zijn kinderen werken meteen hier, met wat erboven
    stond (zoals op elke volgende pagina). Een paginering die deze pagina opende, zoekt vanzelf
    verder, ook zonder zichzelf als ouder."""
    page = Page(wt.parse_html(text), url)
    ex = Extractor(sm, page)
    kept: list[dict[str, Any]] = []
    tasks: list[Task] = []
    queued: set[tuple[str, str]] = set()

    def queue(target: str, parent: str, base: dict[str, Any]) -> None:
        key = (_norm(target), parent)
        if target.startswith(("http://", "https://")) and key not in queued:
            queued.add(key)
            tasks.append(Task(target, parent, base))

    todo: deque[tuple[str, dict[str, Any]]] = deque([(task.parent, task.base)])
    done: list[str] = []
    while todo:
        parent, base = todo.popleft()
        if parent in done:
            continue
        done.append(parent)
        for record in ex.data(parent):
            data = _record(record, base)
            sel = sm.by_id.get(str(record.get("_followSelectorId") or ""))
            follow = str(record.get("_follow") or "")
            if sel is not None and sel.is_pagination:
                if record.get("_here"):
                    todo.append((sel.id, data))
                else:
                    queue(follow, sel.id, data)
            elif sel is not None and follow and sm.children(sel.id):
                queue(follow, sel.id, data)
            elif data:  # een record zonder kolommen (een tabel zonder kolommen) telt niet
                kept.append(data)
    current = sm.by_id.get(task.parent)
    if current is not None and current.is_pagination and current.id not in current.parents:
        for el in page.select(current.query, page.root):
            queue(_page_link(current, el, url), current.id, task.base)
    xml: list[Sel] = []
    for p in done:
        xml.extend(s for s in sm.children(p) if s.is_xml and s not in xml)
    return kept, tasks, xml


async def xml_links(sel: Sel, fetch: Fetch, site: str) -> list[str]:
    """De adressen uit sitemap.xml (ook een sitemap-index; zonder adres: robots.txt, anders
    /sitemap.xml van de site), gefilterd op regex en prioriteit."""
    origin = "{0.scheme}://{0.netloc}".format(urlsplit(site))
    todo = list(sel.xml_urls)
    if not todo:
        try:
            robots, _ = await fetch(f"{origin}/robots.txt")
            todo = ROBOTS_SITEMAP.findall(robots)[:MAX_XML_FILES]
        except Exception:  # noqa: BLE001 - geen robots.txt: dan de gewone plek
            todo = []
        todo = todo or [f"{origin}/sitemap.xml"]
    out: list[str] = []
    done: set[str] = set()
    while todo and len(done) < MAX_XML_FILES and len(out) < MAX_XML_URLS:
        current = todo.pop(0)
        if current in done:
            continue
        done.add(current)
        text, _ = await fetch(current)
        if re.search(r"<sitemapindex\b", text, re.I):
            todo.extend(htmllib.unescape(u) for u in LOC.findall(text))
            continue
        for block in URL_BLOCK.findall(text):
            loc = LOC.search(block)
            if not loc:
                continue
            link = htmllib.unescape(loc.group(1)).strip()
            prio = PRIORITY.search(block)
            if sel.xml_priority and prio and float(prio.group(1) or 0) < sel.xml_priority:
                continue
            if sel.xml_rx is not None and not sel.xml_rx.search(link):
                continue
            if link.startswith(("http://", "https://")) and link not in out:
                out.append(link)
    return out[:MAX_XML_URLS]


async def crawl(
    sm: Sitemap,
    starts: list[str],
    fetch: Fetch,
    *,
    max_pages: int = DEFAULT_PAGES,
    delay_ms: int = 0,
    max_records: int = MAX_RECORDS,
) -> Result:
    """De hele sitemap: elke pagina één keer, in de volgorde waarin ze gevonden worden (zoals de
    wachtrij van WebScraper.io), met de wachttijd tussen de pagina's."""
    out = Result()
    queue: deque[Task] = deque(Task(u, ROOT) for u in starts)
    seen: set[str] = {_norm(u) for u in starts}
    xml_done: set[str] = set()
    first = True

    def add(task: Task) -> dict[str, Any] | None:
        """In de wachtrij (elk adres één keer). Een link naar een bestand (pdf, zip, ...) is
        geen pagina: dan is de link zelf het record."""
        key = _norm(task.url)
        if SKIP_FILES.search(urlsplit(key).path):
            sel = sm.by_id.get(task.parent)
            return task.base if task.base and sel is not None and not sel.is_pagination else None
        if key not in seen:
            seen.add(key)
            queue.append(task)
        return None

    while queue and out.pages < max_pages:
        task = queue.popleft()
        if not first and delay_ms:
            await asyncio.sleep(delay_ms / 1000)
        first = False
        try:
            text, final = await fetch(task.url)
        except sx.SpecError as e:
            out.errors.append(e.code)
            continue
        except Exception as e:  # noqa: BLE001 - de code van de fout (websites.WatchError)
            out.errors.append(str(getattr(e, "code", "") or "unreachable"))
            continue
        out.pages += 1
        records, tasks, xml = await asyncio.to_thread(process, sm, task, text, final)
        for sel in xml:
            if sel.id in xml_done:
                continue
            xml_done.add(sel.id)
            try:
                links = await xml_links(sel, fetch, final)
            except Exception as e:  # noqa: BLE001
                out.errors.append(str(getattr(e, "code", "") or "unreachable"))
                continue
            for link in links:
                record = _record({sel.id: link, f"{sel.id}-href": link}, task.base)
                if sm.children(sel.id):
                    tasks.append(Task(link, sel.id, record))  # zoals een link met kinderen
                else:
                    records.append(record)
        for t in tasks:
            if len(out.links) < 200:
                out.links.append({"url": t.url, "selector": t.parent})
            file = add(t)
            if file is not None:
                records.append(file)
        for record in records:
            out.records.append((record, final))
            if len(out.records) >= max_records:
                out.full = True
                return out
    return out


# --- WebScraper.io-bestanden ---------------------------------------------------------------------


def from_webscraper(raw: Any) -> dict[str, Any]:
    """Een sitemap van WebScraper.io (`_id`, `startUrl`, `selectors`) als opdracht (de velden
    van JobIn). SitemapError als hij niet klopt."""
    if not isinstance(raw, dict):
        raise SitemapError("sitemap")
    starts = raw.get("startUrl") or raw.get("startUrls") or []
    if isinstance(starts, str):
        starts = [starts]
    if not isinstance(starts, list) or not starts:
        raise SitemapError("sitemap")
    sm = clean(raw.get("selectors"))
    name = _text(raw.get("_id") or raw.get("name") or "sitemap", 200)
    return {
        "name": name,
        "urls": [_text(u, 2000) for u in starts],
        "source": "sitemap",
        "fields": stored(sm),
        "max_pages": DEFAULT_PAGES,
        "delay_ms": 2000,
    }


def is_webscraper(raw: Any) -> bool:
    return (
        isinstance(raw, dict) and "selectors" in raw and ("startUrl" in raw or "startUrls" in raw)
    )


def _slug(name: str) -> str:
    """Een _id zoals WebScraper.io ze wil: kleine letters, cijfers, _ en -."""
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-")
    return slug[:60] or "sitemap"


def _wsio_range(url: str, pages: int) -> str:
    return url.replace("{page}", f"[1-{max(1, pages)}]", 1)


def to_webscraper(
    name: str,
    urls: list[str],
    source: str,
    item: str,
    fields: list[dict[str, Any]],
    next_: str,
    max_pages: int,
    detail_field: str = "",
    detail_fields: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Een opdracht als sitemap van WebScraper.io: zelf een sitemap, of een gewone opdracht
    (items → een element-selector, velden → tekst/link/afbeelding/attribuut/HTML, volgende
    pagina → een paginering, het veld met de detailpagina → een link met de detailvelden als
    kinderen)."""
    if source == "sitemap":
        return {"_id": _slug(name), "startUrl": list(urls), "selectors": list(fields)}
    if source != "html":
        raise SitemapError("not_html")
    selectors: list[dict[str, Any]] = []
    parent = ROOT
    if next_:
        selectors.append(
            {
                "id": "volgende-pagina",
                "type": "SelectorPagination",
                "parentSelectors": [ROOT, "volgende-pagina"],
                "selector": next_,
                "multiple": False,
                "paginationType": "auto",
            }
        )
        parent = "volgende-pagina"
    if item:
        selectors.append(
            {
                "id": "item",
                "type": "SelectorElement",
                "parentSelectors": [parent],
                "selector": item,
                "multiple": True,
            }
        )
        parent = "item"
    used = {s["id"] for s in selectors}
    detail = ""
    for f in fields:
        entry = _field_selector(f, parent, used)
        if detail_field and f.get("name") == detail_field and detail_fields and not detail:
            entry["type"], detail = "SelectorLink", entry["id"]
            entry.pop("regex", None)
            entry.pop("extractAttribute", None)
        selectors.append(entry)
    if detail:  # de detailpagina: de velden daar zijn kinderen van de link
        selectors.extend(_field_selector(f, detail, used) for f in detail_fields or [])
    starts = [_wsio_range(u, max_pages) if "{page}" in u else u for u in urls]
    return {"_id": _slug(name), "startUrl": starts, "selectors": selectors}


def _field_selector(f: dict[str, Any], parent: str, used: set[str]) -> dict[str, Any]:
    """Een veld van een gewone opdracht als selector van WebScraper.io."""
    attr = f.get("attr") or "text"
    entry: dict[str, Any] = {
        "id": _unique(_text(f.get("name"), MAX_ID) or "veld", used),
        "parentSelectors": [parent],
        "selector": _text(f.get("selector")) or "_parent_",
        "multiple": bool(f.get("all")),
    }
    if attr == "href":
        entry["type"] = "SelectorLink"
    elif attr == "src":
        entry["type"] = "SelectorImage"
    elif attr == "html":
        entry.update(type="SelectorHTML", regex=f.get("regex") or "")
    elif attr == "text":
        entry.update(type="SelectorText", regex=f.get("regex") or "")
    else:
        entry.update(type="SelectorElementAttribute", extractAttribute=attr)
    if f.get("key"):
        entry["key"] = True
    return entry


def _unique(name: str, used: set[str]) -> str:
    base = name.replace("_", "-").lstrip("-") or "veld"
    out, n = base, 1
    while out in used or out == ROOT:
        n += 1
        out = f"{base}-{n}"
    used.add(out)
    return out
