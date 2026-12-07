"""Van een opgehaalde pagina naar vergelijkbare tekst (plugin websites, app/websites.py).

Alleen de standaardbibliotheek (html.parser, difflib): geen browser, geen lxml.

- HTML wordt een boom; script, style, svg en dergelijke vallen weg. Wat overblijft is tekst, met
  een nieuwe regel na elk blokelement (p, div, li, tr, h1, ...), witruimte samengevoegd.
- Een filter kiest een deel van de pagina: een CSS-selector (`#prijs`, `div.product > span`,
  `table tr`, meerdere met een komma) of een eenvoudige XPath zoals de Chrome-extensie van
  changedetection.io ze stuurt (`//div[@id='prijs']`, `//*[contains(@class,'x')]`,
  `/html/body/div[2]/p`). Wat we niet kennen, geeft FilterError bij het bewaren.
- JSON wordt netjes ingesprongen (gesorteerde sleutels), zodat een andere volgorde geen
  verschil geeft; platte tekst blijft zoals hij is.
- `diff` geeft de regels die erbij kwamen of weg zijn, met wat context.
"""

from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

SKIP = {"script", "style", "noscript", "template", "svg", "head", "iframe", "object", "canvas"}
VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
    "source", "track", "wbr",
}  # fmt: skip
BLOCK = {
    "address", "article", "aside", "blockquote", "br", "dd", "details", "dialog", "div", "dl",
    "dt", "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5",
    "h6", "header", "hr", "li", "main", "nav", "ol", "option", "p", "pre", "section", "summary",
    "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul", "body", "html", "label",
    "button", "select", "textarea", "caption",
}  # fmt: skip
# Een nieuwe <li> sluit de vorige <li>, enz. (HTML laat de eindtag weg)
AUTOCLOSE = {"li", "p", "td", "th", "tr", "option", "dd", "dt"}


class FilterError(ValueError):
    pass


@dataclass(eq=False)
class El:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[El | str] = field(default_factory=list)
    parent: El | None = None


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = El("#document")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs) -> None:
        top = self.stack[-1]
        if tag in AUTOCLOSE and top.tag == tag and len(self.stack) > 1:
            self.stack.pop()
            top = self.stack[-1]
        el = El(tag, {k: (v or "") for k, v in attrs}, [], top)
        top.children.append(el)
        if tag not in VOID:
            self.stack.append(el)

    def handle_startendtag(self, tag: str, attrs) -> None:
        top = self.stack[-1]
        top.children.append(El(tag, {k: (v or "") for k, v in attrs}, [], top))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


def parse_html(html: str) -> El:
    tree = _Tree()
    tree.feed(html)
    tree.close()
    return tree.root


# --- tekst ---------------------------------------------------------------------------------------


def _collect(el: El, out: list[str]) -> None:
    for child in el.children:
        if isinstance(child, str):
            out.append(child)
        elif child.tag in SKIP:
            continue
        else:
            block = child.tag in BLOCK
            if block:
                out.append("\n")
            if child.tag == "img" and child.attrs.get("alt"):
                out.append(child.attrs["alt"])
            _collect(child, out)
            if block:
                out.append("\n")


def clean_lines(raw: str) -> str:
    lines = (re.sub(r"[ \t\r\f\v ]+", " ", line).strip() for line in raw.split("\n"))
    return "\n".join(line for line in lines if line)


def element_text(els: list[El]) -> str:
    out: list[str] = []
    for el in els:
        if el.tag in SKIP:
            continue
        holder = El("#x", children=[el])
        _collect(holder, out)
        out.append("\n")
    return clean_lines("".join(out))


def page_title(root: El) -> str:
    for el in _descendants(root):
        if el.tag == "title":
            return clean_lines(" ".join(c for c in el.children if isinstance(c, str)))[:300]
    return ""


# --- selectors -----------------------------------------------------------------------------------


@dataclass
class Test:
    tag: str = "*"
    id: str | None = None
    classes: tuple[str, ...] = ()
    attrs: tuple[tuple[str, str, str], ...] = ()  # (naam, operator =|~|*|exists, waarde)
    index: int | None = None  # XPath [n], 1-based onder de broers die dezelfde tag hebben

    def matches(self, el: El) -> bool:
        if self.tag != "*" and el.tag != self.tag:
            return False
        if self.id is not None and el.attrs.get("id") != self.id:
            return False
        if self.classes:
            have = el.attrs.get("class", "").split()
            if any(c not in have for c in self.classes):
                return False
        for name, op, value in self.attrs:
            if name not in el.attrs:
                return False
            got = el.attrs[name]
            if op == "=" and got != value:
                return False
            if op == "~" and value not in got.split():
                return False
            if op == "*" and value not in got:
                return False
        return True


Step = tuple[str, Test]  # ("desc" | "child", test)
Selector = list[list[Step]]  # alternatieven (komma), elk een keten


_COMPOUND = re.compile(
    r"^(\*|[a-zA-Z][\w-]*)?((?:#[\w-]+|\.[\w-]+|\[[\w-]+(?:[~*]?=(?:\"[^\"]*\"|'[^']*'|[^\]]*))?\])*)$"
)
_PART = re.compile(r"#([\w-]+)|\.([\w-]+)|\[([\w-]+)(?:([~*]?=)(\"[^\"]*\"|'[^']*'|[^\]]*))?\]")


def _css_compound(text: str) -> Test:
    m = _COMPOUND.match(text)
    if not m or not text:
        raise FilterError(text)
    test = Test(tag=(m.group(1) or "*").lower())
    classes: list[str] = []
    attrs: list[tuple[str, str, str]] = []
    for pm in _PART.finditer(m.group(2) or ""):
        if pm.group(1):
            test.id = pm.group(1)
        elif pm.group(2):
            classes.append(pm.group(2))
        else:
            op = {"=": "=", "~=": "~", "*=": "*"}.get(pm.group(4) or "", "exists")
            value = (pm.group(5) or "").strip("\"'")
            attrs.append((pm.group(3).lower(), op, value))
    test.classes, test.attrs = tuple(classes), tuple(attrs)
    return test


def _css(text: str) -> Selector:
    out: Selector = []
    for alt in text.split(","):
        tokens = re.sub(r"\s*>\s*", " > ", alt.strip()).split()
        if not tokens:
            raise FilterError(text)
        chain: list[Step] = []
        axis = "desc"
        for tok in tokens:
            if tok == ">":
                if not chain or axis == "child":
                    raise FilterError(text)
                axis = "child"
                continue
            chain.append((axis, _css_compound(tok)))
            axis = "desc"
        if axis == "child":
            raise FilterError(text)
        out.append(chain)
    return out


_XSTEP = re.compile(r"(//|/)(\*|[a-zA-Z][\w-]*)((?:\[[^\]]+\])*)")
_XPRED = re.compile(r"\[([^\]]+)\]")
_XATTR = re.compile(r"^@([\w-]+)\s*=\s*(\"[^\"]*\"|'[^']*')$")
_XCONTAINS = re.compile(r"^contains\(\s*@([\w-]+)\s*,\s*(\"[^\"]*\"|'[^']*')\s*\)$")
_XHAS = re.compile(r"^@([\w-]+)$")


def _xpath(text: str) -> Selector:
    out: Selector = []
    for alt in text.split("|"):
        alt = alt.strip()
        chain: list[Step] = []
        pos = 0
        while pos < len(alt):
            m = _XSTEP.match(alt, pos)
            if not m:
                raise FilterError(text)
            test = Test(tag=m.group(2).lower())
            attrs: list[tuple[str, str, str]] = []
            for pred in _XPRED.findall(m.group(3) or ""):
                pred = pred.strip()
                if pred.isdigit():
                    test.index = int(pred)
                elif am := _XATTR.match(pred):
                    name, value = am.group(1).lower(), am.group(2)[1:-1]
                    if name == "id":
                        test.id = value
                    else:
                        attrs.append((name, "=", value))
                elif cm := _XCONTAINS.match(pred):
                    attrs.append((cm.group(1).lower(), "*", cm.group(2)[1:-1]))
                elif hm := _XHAS.match(pred):
                    attrs.append((hm.group(1).lower(), "exists", ""))
                else:
                    raise FilterError(text)
            test.attrs = tuple(attrs)
            chain.append(("desc" if m.group(1) == "//" else "child", test))
            pos = m.end()
        if not chain:
            raise FilterError(text)
        out.append(chain)
    return out


def compile_filter(text: str) -> Selector | None:
    """Een filter: XPath als hij met / of xpath: begint, anders CSS. Leeg = de hele pagina."""
    text = (text or "").strip()
    if not text:
        return None
    if text.lower().startswith("xpath:"):
        return _xpath(text[6:].strip())
    if text.startswith("/") or text.startswith("("):
        return _xpath(text.strip("()"))
    return _css(text)


def _descendants(el: El):
    for child in el.children:
        if isinstance(child, El):
            yield child
            yield from _descendants(child)


def descendants(el: El) -> list[El]:
    """Alle elementen onder el, in de volgorde van de pagina (ook voor de webscraper)."""
    return list(_descendants(el))


def _elements(el: El) -> list[El]:
    return [c for c in el.children if isinstance(c, El)]


def _position_ok(el: El, test: Test) -> bool:
    if test.index is None:
        return True
    parent = el.parent
    if parent is None:
        return test.index == 1
    same = [c for c in _elements(parent) if test.matches(c)]
    return test.index - 1 < len(same) and same[test.index - 1] is el


def select(root: El, selector: Selector) -> list[El]:
    found: list[El] = []
    for chain in selector:
        current = [root]
        for axis, test in chain:
            nxt: list[El] = []
            seen: set[int] = set()
            for el in current:
                pool = _descendants(el) if axis == "desc" else iter(_elements(el))
                for cand in pool:
                    if id(cand) not in seen and test.matches(cand) and _position_ok(cand, test):
                        seen.add(id(cand))
                        nxt.append(cand)
            current = nxt
        found.extend(el for el in current if el not in found)
    return found


# --- van inhoud naar tekst -----------------------------------------------------------------------


@dataclass
class Page:
    text: str
    title: str = ""
    matched: bool = True  # False: het filter vond niets


def to_text(body: str, content_type: str, flt: str = "") -> Page:
    ctype = content_type.split(";")[0].strip().lower()
    stripped = body.lstrip()
    if "json" in ctype or (not ctype and stripped[:1] in "{["):
        try:
            return Page(json.dumps(json.loads(body), indent=2, sort_keys=True, ensure_ascii=False))
        except ValueError:
            pass
    if "html" in ctype or "xml" in ctype or stripped[:1] == "<":
        root = parse_html(body)
        title = page_title(root)
        selector = compile_filter(flt)
        if selector is None:
            body_el = next((e for e in _descendants(root) if e.tag == "body"), root)
            return Page(element_text([body_el]), title)
        els = select(root, selector)
        return Page(element_text(els), title, matched=bool(els))
    return Page(clean_lines(body))


def drop_ignored(text: str, ignore: str) -> str:
    needles = [n.strip().lower() for n in (ignore or "").splitlines() if n.strip()]
    if not needles:
        return text
    return "\n".join(
        line for line in text.split("\n") if not any(n in line.lower() for n in needles)
    )


# --- verschillen ---------------------------------------------------------------------------------


def diff(old: str, new: str, context: int = 3) -> dict:
    """{added, removed, lines: [{t: "same"|"add"|"del"|"skip", text}]}; "skip" = n regels
    zonder wijziging weggelaten (text = het aantal)."""
    a, b = old.split("\n") if old else [], new.split("\n") if new else []
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    lines: list[dict] = []
    added = removed = 0
    ops = sm.get_opcodes()
    for i, (op, i1, i2, j1, j2) in enumerate(ops):
        if op == "equal":
            block = a[i1:i2]
            head = context if i > 0 else 0
            tail = context if i < len(ops) - 1 else 0
            if len(block) > head + tail + 1:
                lines += [{"t": "same", "text": s} for s in block[:head]]
                lines.append({"t": "skip", "text": str(len(block) - head - tail)})
                lines += [{"t": "same", "text": s} for s in block[len(block) - tail :]]
            else:
                lines += [{"t": "same", "text": s} for s in block]
            continue
        if op in ("delete", "replace"):
            lines += [{"t": "del", "text": s} for s in a[i1:i2]]
            removed += i2 - i1
        if op in ("insert", "replace"):
            lines += [{"t": "add", "text": s} for s in b[j1:j2]]
            added += j2 - j1
    if len(lines) == 1 and lines[0]["t"] == "skip":
        lines = []
    return {"added": added, "removed": removed, "lines": lines}
