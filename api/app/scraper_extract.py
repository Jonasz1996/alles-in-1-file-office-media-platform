"""Webscraper: de items uit een pagina halen (plugin webscraper, app/scraper.py,
docs/webscraper.md). Alleen de standaardbibliotheek, bovenop de HTML-boom en de selectors van
Websites volgen (app/websites_text.py) en de selectors van app/scraper_css.py (CSS zoals jQuery:
`:eq(1)`, `:contains()`, `:has()`, `+`, `~`; en eenvoudige XPath).

- HTML: `item` kiest de elementen die zich herhalen (een productkaart, een tabelrij, een
  zoekresultaat). Elk veld is een selector binnen zo'n element (leeg = het element zelf) en wat
  ervan: de tekst, de HTML, een link (href, als volledig adres), een afbeelding (src, ook
  data-src en srcset) of een ander attribuut. Zonder `item` is de hele pagina één item.
- JSON: `item` is een pad met punten naar de lijst ("data.results"; "*" = elk element), elk veld
  een pad binnen een item ("prijs.bedrag", "fotos.0.url").
- Een regex haalt er een stuk uit: de eerste groep als die er is, anders wat overeenkomt.
- "Alle": elk gevonden element (een lijst), anders alleen het eerste.
- De volgende pagina: een selector naar de link (HTML) of een pad naar het adres (JSON).
- De sleutel van een item, om nieuw en gewijzigd te herkennen: de velden met "sleutel" aan,
  anders alle velden samen.
- `suggest`: voorstellen voor wie geen CSS kent: de elementen die zich herhalen (met hun aantal),
  en voor het eerste item een titel, link, afbeelding en prijs (of de kolommen van een tabel).
"""

from __future__ import annotations

import hashlib
import html as htmllib
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin

from app import scraper_css as css
from app import websites_text as wt

MAX_FIELDS = 30
MAX_ITEMS_PAGE = 500
MAX_ALL = 100  # waarden per veld met "alle"
MAX_VALUE = 5000  # tekens per waarde
MAX_HTML = 20000
MAX_REGEX = 200
MAX_SELECTOR = 1000
SOURCES = ("html", "json")
ATTRS = ("text", "html", "href", "src")
# Een veldnaam: zonder _ vooraan (de export zet daar zijn eigen velden: _found, _page, ...)
NAME = re.compile(r"^[^_\x00-\x1f][^\x00-\x1f]{0,59}$")
ATTR_NAME = re.compile(r"^[a-zA-Z_:][\w:.-]{0,60}$")
PATH = re.compile(r"^[^.\s]+(?:\.[^.\s]+)*$")
CLASS = re.compile(r"^[A-Za-z_][\w-]*$")
# (a+)+, (a*)*, (\w+\s?)*: een regex die op een lange tekst bijna eindeloos kan zoeken
NESTED = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*[+*{]")
NOT_ITEM = wt.SKIP | {
    "html", "body", "br", "hr", "img", "meta", "link", "input", "option", "source", "path",
    "title", "base", "wbr", "col", "colgroup", "thead", "tbody", "tfoot",
}  # fmt: skip


class SpecError(ValueError):
    """Een opdracht die niet klopt: code (selector, regex, regex_slow, field_name, field_attr,
    fields, no_fields, path, source, not_json) en het veld waarover het gaat."""

    def __init__(self, code: str, about: str = ""):
        super().__init__(code)
        self.code = code
        self.about = about


@dataclass
class Field:
    name: str
    selector: str = ""
    attr: str = "text"
    regex: str = ""
    all: bool = False
    key: bool = False
    sel: Any = None
    rx: re.Pattern[str] | None = None

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "selector": self.selector,
            "attr": self.attr,
            "regex": self.regex,
            "all": self.all,
            "key": self.key,
        }


@dataclass
class Spec:
    source: str = "html"
    item: str = ""
    fields: list[Field] = field(default_factory=list)
    next: str = ""
    item_sel: Any = None
    next_sel: Any = None


@dataclass
class Extract:
    items: list[dict[str, Any]]
    next_url: str | None = None
    title: str = ""
    found: int = 0  # elementen die `item` vond (ook de lege)


# --- de opdracht nakijken ------------------------------------------------------------------------


def compile_selector(text: str, about: str = "") -> css.Query | None:
    """CSS zoals jQuery (app/scraper_css.py) of een eenvoudige XPath; leeg = None."""
    text = (text or "").strip()
    if len(text) > MAX_SELECTOR:
        raise SpecError("selector", about)
    try:
        return css.compile_query(text)
    except css.SelectorError as e:
        raise SpecError("selector", about) from e


def check_path(text: str, about: str = "") -> str:
    text = (text or "").strip()
    if text and (len(text) > MAX_SELECTOR or not PATH.match(text)):
        raise SpecError("path", about)
    return text


def compile_regex(text: str, about: str = "") -> re.Pattern[str] | None:
    if not text:
        return None
    if len(text) > MAX_REGEX:
        raise SpecError("regex", about)
    if NESTED.search(text):
        raise SpecError("regex_slow", about)
    try:
        return re.compile(text)
    except re.error as e:
        raise SpecError("regex", about) from e


def clean_fields(raw: Any, source: str, *, allow_empty: bool = False) -> list[Field]:
    if not isinstance(raw, list) or len(raw) > MAX_FIELDS:
        raise SpecError("fields")
    out: list[Field] = []
    names: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            raise SpecError("fields")
        name = str(entry.get("name") or "").strip()
        if not NAME.match(name) or name.lower() in names:
            raise SpecError("field_name", name)
        names.add(name.lower())
        f = Field(
            name=name,
            selector=str(entry.get("selector") or "").strip(),
            attr=str(entry.get("attr") or "text").strip() or "text",
            regex=str(entry.get("regex") or ""),
            all=bool(entry.get("all")),
            key=bool(entry.get("key")),
        )
        if source == "json":
            f.attr = "text"
            f.selector = check_path(f.selector, name)
        else:
            if f.attr not in ATTRS and not ATTR_NAME.match(f.attr):
                raise SpecError("field_attr", name)
            f.sel = compile_selector(f.selector, name)
        f.rx = compile_regex(f.regex, name)
        out.append(f)
    if not out and not allow_empty:
        raise SpecError("no_fields")
    return out


def make_spec(source: str, item: str, fields: Any, next_: str = "") -> Spec:
    if source not in SOURCES:
        raise SpecError("source")
    spec = Spec(source=source, item=(item or "").strip(), next=(next_ or "").strip())
    spec.fields = clean_fields(fields, source)
    if source == "json":
        check_path(spec.item, "item")
        check_path(spec.next, "next")
    else:
        spec.item_sel = compile_selector(spec.item, "item")
        spec.next_sel = compile_selector(spec.next, "next")
    return spec


# --- waarden -------------------------------------------------------------------------------------


def _clip(text: str) -> str:
    return text[:MAX_VALUE]


def _regex(rx: re.Pattern[str] | None, value: str) -> str:
    if rx is None:
        return value
    m = rx.search(value)
    if m is None:
        return ""
    return (m.group(1) if rx.groups else m.group(0)) or ""


def to_html(el: wt.El) -> str:
    """Het element terug als HTML (zonder script en style), voor het veld "HTML"."""
    out: list[str] = []

    def walk(node: wt.El | str) -> None:
        if isinstance(node, str):
            out.append(htmllib.escape(node, quote=False))
            return
        if node.tag in wt.SKIP:
            return
        attrs = "".join(f' {k}="{htmllib.escape(v)}"' for k, v in node.attrs.items())
        out.append(f"<{node.tag}{attrs}>")
        if node.tag in wt.VOID:
            return
        for child in node.children:
            walk(child)
        out.append(f"</{node.tag}>")

    walk(el)
    return "".join(out)[:MAX_HTML]


def _srcset(value: str) -> str:
    first = value.split(",")[0].strip()
    return first.split()[0] if first else ""


def _absolute(base: str, value: str) -> str:
    value = value.strip()
    if not value or value.lower().startswith(("javascript:", "data:", "#")):
        return ""
    return urljoin(base, value)


def absolute(base: str, value: str) -> str:
    """Een volledig adres (leeg voor javascript:, data: en #)."""
    return _absolute(base, value)


def html_value(el: wt.El, attr: str, base: str) -> str:
    if attr == "text":
        return _clip(" ".join(wt.element_text([el]).split()))
    if attr == "html":
        return to_html(el)
    if attr == "href":
        link = (
            el
            if "href" in el.attrs
            else next((d for d in wt.descendants(el) if "href" in d.attrs), None)
        )
        return _absolute(base, link.attrs["href"]) if link is not None else ""
    if attr == "src":
        img = el
        if el.tag != "img" and not {"src", "data-src"} & el.attrs.keys():
            img = next((d for d in wt.descendants(el) if d.tag == "img"), None)
        if img is None:
            return ""
        a = img.attrs
        src = a.get("src", "")
        if src.startswith("data:"):  # een plaatshouder tot de echte afbeelding laadt
            src = ""
        value = (
            a.get("data-src")
            or a.get("data-lazy-src")
            or src
            or _srcset(a.get("srcset") or a.get("data-srcset") or "")
        )
        return _absolute(base, value)
    return _clip(el.attrs.get(attr.lower(), ""))


def _json_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _clip(value)
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, list) and all(not isinstance(v, dict | list) for v in value):
        return _clip(", ".join(_json_str(v) for v in value))
    return _clip(json.dumps(value, ensure_ascii=False, sort_keys=True))


def json_path(value: Any, path: str) -> list[Any]:
    """Alle waarden op dit pad: "a.b.0" (een sleutel of een plaats in een lijst, ook -1 voor de
    laatste), "*" = elk element van een lijst of elke waarde van een object."""
    current = [value]
    if not path:
        return current
    for part in path.split("."):
        nxt: list[Any] = []
        for v in current:
            if part == "*":
                if isinstance(v, list):
                    nxt.extend(v)
                elif isinstance(v, dict):
                    nxt.extend(v.values())
            elif isinstance(v, dict):
                if part in v:
                    nxt.append(v[part])
            elif isinstance(v, list) and re.fullmatch(r"-?\d+", part):
                i = int(part)
                if -len(v) <= i < len(v):
                    nxt.append(v[i])
        current = nxt
    return current


def is_empty(data: dict[str, Any]) -> bool:
    return all(v in ("", [], None) for v in data.values())


def item_key(data: dict[str, Any], fields: list[Field]) -> str:
    """De sleutel (sha256) van een item: de sleutelvelden, of alle velden als er geen zijn (of als
    ze allemaal leeg zijn)."""
    names = [f.name for f in fields if f.key]
    part = {n: data.get(n) for n in names}
    if not names or is_empty(part):
        part = data
    return hashlib.sha256(json.dumps(part, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# --- uithalen ------------------------------------------------------------------------------------


def fields_html(el: wt.El, fields: list[Field], base: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for f in fields:
        els = [el] if f.sel is None else f.sel.select(el)
        if f.all:
            values = [_regex(f.rx, html_value(e, f.attr, base)) for e in els[:MAX_ALL]]
            data[f.name] = [v for v in values if v]
        else:
            data[f.name] = _regex(f.rx, html_value(els[0], f.attr, base)) if els else ""
    return data


def _fields_json(item: Any, fields: list[Field]) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for f in fields:
        found = json_path(item, f.selector)
        if f.all:
            if len(found) == 1 and isinstance(found[0], list):
                found = found[0]
            values = [_regex(f.rx, _json_str(v)) for v in found[:MAX_ALL]]
            data[f.name] = [v for v in values if v]
        else:
            data[f.name] = _regex(f.rx, _json_str(found[0])) if found else ""
    return data


def body_of(root: wt.El) -> wt.El:
    return next((e for e in wt.descendants(root) if e.tag == "body"), root)


def parse_json(body: str) -> Any:
    try:
        return json.loads(body)
    except ValueError as e:
        raise SpecError("not_json") from e


def extract(body: str, base: str, spec: Spec) -> Extract:
    """De items van één pagina, het adres van de volgende pagina en de titel."""
    if spec.source == "json":
        root = parse_json(body)
        found = json_path(root, spec.item)
        if len(found) == 1 and isinstance(found[0], list):
            found = found[0]
        items = [_fields_json(it, spec.fields) for it in found[:MAX_ITEMS_PAGE]]
        nxt = None
        if spec.next:
            link = next((v for v in json_path(root, spec.next) if isinstance(v, str)), "")
            nxt = _absolute(base, link) or None
        return Extract([d for d in items if not is_empty(d)], nxt, found=len(found))
    root = wt.parse_html(body)
    els = [body_of(root)] if spec.item_sel is None else spec.item_sel.select(root)
    items = [fields_html(el, spec.fields, base) for el in els[:MAX_ITEMS_PAGE]]
    nxt = None
    if spec.next_sel is not None:
        for el in spec.next_sel.select(root):
            nxt = html_value(el, "href", base) or None
            if nxt:
                break
    return Extract([d for d in items if not is_empty(d)], nxt, wt.page_title(root), len(els))


def detail(body: str, base: str, source: str, fields: list[Field]) -> dict[str, Any]:
    """De extra velden van een detailpagina (de hele pagina is het item)."""
    if source == "json":
        return _fields_json(parse_json(body), fields)
    return fields_html(body_of(wt.parse_html(body)), fields, base)


def page_url(url: str, page: int) -> str:
    return url.replace("{page}", str(page))


# --- voorstellen ---------------------------------------------------------------------------------


def _classes(el: wt.El) -> list[str]:
    return [c for c in el.attrs.get("class", "").split() if CLASS.match(c)][:2]


def _simple(el: wt.El, use_id: bool = True) -> str:
    """tag, tag#id of tag.klasse: een korte selector voor één element (binnen een item geen id:
    die is in elk item anders)."""
    if use_id and CLASS.match(el.attrs.get("id", "")):
        return f"{el.tag}#{el.attrs['id']}"
    classes = _classes(el)
    return el.tag + "".join(f".{c}" for c in classes[:1])


def _item_selector(el: wt.El) -> str:
    classes = _classes(el)
    if classes:
        return el.tag + "".join(f".{c}" for c in classes)
    parent = el.parent
    if parent is not None and parent.tag not in ("#document", "html", "body"):
        return f"{_simple(parent)} > {el.tag}"
    return el.tag


def _inner_selector(item: wt.El, target: wt.El) -> str:
    """Een selector binnen het item die het doel als eerste vindt (anders gewoon de tag)."""
    if target is item:
        return ""
    for candidate in (_simple(target, use_id=False), target.tag):
        try:
            sel = wt.compile_filter(candidate)
        except wt.FilterError:
            continue
        hits = wt.select(item, sel) if sel is not None else []
        if hits and hits[0] is target:
            return candidate
    return target.tag


def suggest_items(root: wt.El, limit: int = 8) -> list[dict[str, Any]]:
    """Elementen die zich herhalen (dezelfde tag en klassen onder dezelfde ouder, minstens drie
    keer) met hun selector, het aantal op de pagina en de tekst van het eerste."""
    groups: dict[tuple[int, str, tuple[str, ...]], list[wt.El]] = {}
    for el in wt.descendants(root):
        if el.tag in NOT_ITEM:
            continue
        sig = (id(el.parent), el.tag, tuple(sorted(_classes(el))))
        groups.setdefault(sig, []).append(el)
    scored: list[tuple[float, str, int, str]] = []
    seen: set[str] = set()
    # De grootste groepen eerst, hoogstens 60: elk voorstel doorzoekt de hele pagina
    biggest = sorted((g for g in groups.values() if len(g) >= 3), key=len, reverse=True)
    for els in biggest[:60]:
        selector = _item_selector(els[0])
        if selector in seen:
            continue
        seen.add(selector)
        try:
            compiled = wt.compile_filter(selector)
        except wt.FilterError:
            continue
        count = len(wt.select(root, compiled)) if compiled is not None else 0
        texts = [" ".join(wt.element_text([e]).split()) for e in els[:5]]
        filled = [t for t in texts if t]
        if count < 3 or not filled:
            continue
        size = sum(min(len(t), 200) for t in filled) / len(filled)
        links = any(e.tag == "a" or any(d.tag == "a" for d in wt.descendants(e)) for e in els[:3])
        rich = sum(1 for d in wt.descendants(els[0]) if d.tag not in wt.SKIP)
        score = min(count, 100) * size * (1.5 if links else 1.0) * (1 + min(rich, 20) / 10)
        scored.append((score, selector, count, filled[0][:160]))
    scored.sort(key=lambda s: -s[0])
    return [{"selector": s, "count": n, "sample": sample} for _, s, n, sample in scored[:limit]]


_PRICE = re.compile(r"(€|eur\b|\$|£)\s?\d|\d[\d.,]*\s?(€|eur\b)", re.IGNORECASE)


def suggest_fields(item: wt.El) -> list[dict[str, Any]]:
    """Velden voor dit item: bij een tabelrij de kolommen, anders titel, link, afbeelding en
    prijs (wat er is), of anders de tekst van het hele item."""
    if item.tag == "tr":
        cells = [c for c in item.children if isinstance(c, wt.El) and c.tag in ("td", "th")]
        heads = _table_heads(item)
        out = []
        for i, _ in enumerate(cells[:12], start=1):
            name = heads[i - 1] if i - 1 < len(heads) and heads[i - 1] else f"kolom {i}"
            if any(f["name"].lower() == name.lower() for f in out):
                name = f"{name} {i}"
            tag = cells[i - 1].tag
            out.append({"name": name[:60], "selector": f"/{tag}[{_nth(cells, i - 1)}]",
                        "attr": "text", "regex": "", "all": False, "key": i == 1})  # fmt: skip
        if out:
            return out
    inside = wt.descendants(item)
    out: list[dict[str, Any]] = []

    def add(name: str, target: wt.El, attr: str = "text", key: bool = False) -> None:
        out.append({"name": name, "selector": _inner_selector(item, target), "attr": attr,
                    "regex": "", "all": False, "key": key})  # fmt: skip

    heading = next((d for d in inside if d.tag in ("h1", "h2", "h3", "h4", "h5", "h6")), None)
    link = item if "href" in item.attrs else next((d for d in inside if "href" in d.attrs), None)
    if heading is not None:
        add("titel", heading)
    elif link is not None and " ".join(wt.element_text([link]).split()):
        add("titel", link)
    if link is not None:
        add("link", link, "href", key=True)
    img = next((d for d in inside if d.tag == "img"), None)
    if img is not None:
        add("afbeelding", img, "src")
    price = next(
        (
            d
            for d in inside
            if any(w in d.attrs.get("class", "").lower() for w in ("price", "prijs", "amount"))
        ),
        None,
    )
    if price is None:
        price = next(
            (
                d
                for d in reversed(inside)
                if _PRICE.search(" ".join(c for c in d.children if isinstance(c, str)))
            ),
            None,
        )
    if price is not None:
        add("prijs", price)
    if not out:
        add("tekst", item)
    return out


def _nth(cells: list[wt.El], index: int) -> int:
    """XPath-plaats van cel `index` onder de cellen met dezelfde tag (td[2], th[1])."""
    tag = cells[index].tag
    return sum(1 for c in cells[: index + 1] if c.tag == tag)


def _table_heads(row: wt.El) -> list[str]:
    table = row.parent
    while table is not None and table.tag != "table":
        table = table.parent
    if table is None:
        return []
    for tr in (d for d in wt.descendants(table) if d.tag == "tr"):
        ths = [c for c in tr.children if isinstance(c, wt.El) and c.tag == "th"]
        if ths and tr is not row:
            return [" ".join(wt.element_text([c]).split())[:60] for c in ths]
    return []


def suggest_json(root: Any, limit: int = 8) -> list[dict[str, Any]]:
    """Lijsten met objecten in een JSON-antwoord: het pad, het aantal en de sleutels van het
    eerste object (de velden)."""
    out: list[dict[str, Any]] = []

    def walk(value: Any, path: str, depth: int) -> None:
        if depth > 4 or len(out) >= limit:
            return
        if isinstance(value, list):
            objs = [v for v in value if isinstance(v, dict)]
            if objs:
                keys = [k for k, v in objs[0].items() if not isinstance(v, dict | list)][:15]
                out.append({"selector": path, "count": len(value), "sample": ", ".join(keys)})
                walk(objs[0], f"{path}.0" if path else "0", depth + 1)
            return
        if isinstance(value, dict):
            for k, v in value.items():
                if "." not in k and " " not in k:
                    walk(v, f"{path}.{k}" if path else k, depth + 1)

    walk(root, "", 0)
    return out


def suggest_json_fields(item: Any) -> list[dict[str, Any]]:
    if not isinstance(item, dict):
        return [{"name": "waarde", "selector": "", "attr": "text", "regex": "", "all": False,
                 "key": False}]  # fmt: skip
    out = []
    for k, v in item.items():
        if isinstance(v, dict | list) or "." in k or " " in k or not k:
            continue
        out.append({"name": k[:60], "selector": k, "attr": "text", "regex": "", "all": False,
                    "key": k.lower() in ("id", "uuid", "url", "link", "slug")})  # fmt: skip
        if len(out) >= 15:
            break
    return out


def suggest(body: str, source: str, item: str = "") -> dict[str, Any]:
    """{items: [{selector, count, sample}], fields: [veld]}: de velden voor `item` als dat er is
    (anders voor het eerste voorstel)."""
    if source == "json":
        root = parse_json(body)
        items = suggest_json(root)
        path = item or (items[0]["selector"] if items else "")
        found = json_path(root, path)
        if len(found) == 1 and isinstance(found[0], list):
            found = found[0]
        return {"items": items, "fields": suggest_json_fields(found[0]) if found else []}
    root = wt.parse_html(body)
    items = suggest_items(root)
    selector = item or (items[0]["selector"] if items else "")
    first: wt.El | None = None
    if selector:
        try:
            compiled = css.compile_query(selector)
        except css.SelectorError:
            compiled = None
        hits = compiled.select(root) if compiled is not None else []
        # Bij een tabel niet de kopregel (alleen th) maar de eerste rij met gewone cellen
        first = next(
            (h for h in hits[:10] if h.tag != "tr" or any(_is_td(c) for c in h.children)),
            hits[0] if hits else None,
        )
    return {"items": items, "fields": suggest_fields(first) if first is not None else []}


def _is_td(node: wt.El | str) -> bool:
    return isinstance(node, wt.El) and node.tag == "td"
