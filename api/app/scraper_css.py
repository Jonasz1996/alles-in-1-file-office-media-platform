"""CSS-selectors zoals jQuery ze kent, op de HTML-boom van app/websites_text.py (plugin
webscraper, docs/webscraper.md). Alleen de standaardbibliotheek.

Waarom een eigen motor naast die van Websites volgen: de snelle modus maakt selectors als
`> div.info > span:eq(1)` (de tweede span in een rij) en sitemaps van WebScraper.io gebruiken alles
wat jQuery kent (`:contains("Volgende")`, `:has(.prijs)`, `:not(:first)`, `li.active + li > a`).

- Combinators: spatie (afstammeling), `>`, `+` en `~`; ook vooraan (`> li` = kinderen van het
  element waarin je zoekt), en lijsten met een komma.
- Delen: tag of `*`, `#id`, `.klasse`, `[attr]`, `[attr=v]` met `=`, `~=`, `|=`, `^=`, `$=`, `*=`
  en `!=` (jQuery), met `i` achteraan voor hoofdletterongevoelig.
- Pseudo's: :first-child, :last-child, :only-child, :nth-child(an+b), :nth-last-child,
  :first-of-type, :last-of-type, :only-of-type, :nth-of-type, :nth-last-of-type, :empty, :root,
  :scope, :not(), :is(), :where(), :matches(), :has(), :contains(), :header, :link, :parent,
  :checked, :selected, :disabled, :enabled, :input, :button, :visible en :hidden (zonder browser
  geschat: het attribuut hidden, style met display:none of visibility:hidden, type=hidden).
- jQuery-posities op de reeks tot dan: :eq(n) (ook negatief), :first, :last, :gt(n), :lt(n),
  :even, :odd. `li:eq(0)` is dus de eerste li van alle treffers, zoals in jQuery.
- Zoeken gaat zoals jQuery's find(): alleen binnen het element (de hele keten), in de volgorde
  van de pagina, zonder dubbels.
- Begint de tekst met `/`, `(` of `xpath:`, dan is het een eenvoudige XPath (die van Websites
  volgen, app/websites_text.py).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from app import websites_text as wt

MAX_SELECTOR = 1000
MAX_DEPTH = 8  # :not(:has(:not(...))) en zo, niet eindeloos diep


class SelectorError(ValueError):
    """Een selector die we niet begrijpen."""


# --- tokens -------------------------------------------------------------------------------------

_HEX = re.compile(r"[0-9a-fA-F]{1,6}")
_NAME_CHAR = re.compile(r"[\w\- -\U0010ffff]")
_WS = " \t\r\n\f"


class _Reader:
    def __init__(self, text: str):
        self.text = text
        self.pos = 0

    def peek(self, n: int = 0) -> str:
        i = self.pos + n
        return self.text[i] if i < len(self.text) else ""

    def done(self) -> bool:
        return self.pos >= len(self.text)

    def skip_ws(self) -> bool:
        start = self.pos
        while self.peek() and self.peek() in _WS:
            self.pos += 1
        return self.pos > start

    def ident(self) -> str:
        """Een naam met CSS-escapes (`md\\:flex`, `\\31 23`)."""
        out: list[str] = []
        while not self.done():
            c = self.peek()
            if c == "\\":
                nxt = self.peek(1)
                if not nxt:
                    raise SelectorError(self.text)
                m = _HEX.match(self.text, self.pos + 1)
                if m:
                    out.append(chr(int(m.group(0), 16)))
                    self.pos = m.end()
                    if self.peek() in _WS and self.peek():
                        self.pos += 1
                else:
                    out.append(nxt)
                    self.pos += 2
            elif _NAME_CHAR.match(c):
                out.append(c)
                self.pos += 1
            else:
                break
        return "".join(out)

    def string(self) -> str:
        quote = self.peek()
        self.pos += 1
        out: list[str] = []
        while True:
            c = self.peek()
            if not c:
                raise SelectorError(self.text)
            if c == "\\":
                out.append(self.peek(1))
                self.pos += 2
                continue
            self.pos += 1
            if c == quote:
                return "".join(out)
            out.append(c)

    def until_close(self) -> str:
        """De tekst tot de bijbehorende `)` (met haakjes en strings erin)."""
        depth = 1
        start = self.pos
        while not self.done():
            c = self.peek()
            if c in "\"'":
                self.string()
                continue
            if c == "\\":
                self.pos += 2
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    inner = self.text[start : self.pos]
                    self.pos += 1
                    return inner
            self.pos += 1
        raise SelectorError(self.text)


# --- de vorm ------------------------------------------------------------------------------------

Test = Callable[[wt.El, "_Ctx"], bool]
SetFilter = Callable[[list[wt.El], "_Ctx"], list[wt.El]]


@dataclass
class Compound:
    tag: str = "*"
    # Filters in de volgorde van de tekst: ("el", test) per element, ("set", filter) op de reeks
    filters: list[tuple[str, Test | SetFilter]] = field(default_factory=list)
    scope: bool = False  # :scope (of _parent_): het element zelf waarin je zoekt

    def element_ok(self, el: wt.El, ctx: _Ctx) -> bool:
        if self.tag != "*" and el.tag != self.tag:
            return False
        for kind, f in self.filters:
            if kind == "el" and not f(el, ctx):  # type: ignore[call-arg]
                return False
        return True

    def positional(self) -> bool:
        return any(kind == "set" for kind, _ in self.filters)

    def apply(self, cands: list[wt.El], ctx: _Ctx) -> list[wt.El]:
        """De kandidaten (in paginavolgorde) door alle filters, in de volgorde van de tekst."""
        out = [el for el in cands if self.tag == "*" or el.tag == self.tag]
        for kind, f in self.filters:
            if kind == "el":
                out = [el for el in out if f(el, ctx)]  # type: ignore[call-arg]
            else:
                out = f(out, ctx)  # type: ignore[call-arg]
        return out


@dataclass
class Complex:
    """Een keten: (combinator, deel), de eerste combinator is " " tenzij de tekst met >, + of ~
    begint."""

    steps: list[tuple[str, Compound]]


class _Ctx:
    """Wat een zoektocht onthoudt: de volgorde van de elementen en de broers per ouder."""

    def __init__(self, scope: wt.El):
        self.scope = scope
        self.order: dict[int, tuple[int, int]] = {}
        self.kids: dict[int, list[wt.El]] = {}
        self.texts: dict[int, str] = {}
        n = 0
        stack: list[tuple[wt.El, bool]] = [(scope, False)]
        # Pre-order nummers: (start, einde) per element, zo zie je snel wie onder wie zit
        while stack:
            el, closing = stack.pop()
            if closing:
                start = self.order[id(el)][0]
                self.order[id(el)] = (start, n - 1)
                continue
            self.order[id(el)] = (n, n)
            n += 1
            stack.append((el, True))
            for child in reversed(el.children):
                if isinstance(child, wt.El):
                    stack.append((child, False))

    def index(self, el: wt.El) -> int:
        got = self.order.get(id(el))
        return got[0] if got else -1

    def inside(self, el: wt.El, top: wt.El) -> bool:
        a, b = self.order.get(id(top), (0, -1))
        i = self.index(el)
        return a < i <= b

    def siblings(self, parent: wt.El | None) -> list[wt.El]:
        if parent is None:
            return []
        got = self.kids.get(id(parent))
        if got is None:
            got = [c for c in parent.children if isinstance(c, wt.El)]
            self.kids[id(parent)] = got
        return got

    def text(self, el: wt.El) -> str:
        got = self.texts.get(id(el))
        if got is None:
            parts: list[str] = []
            _raw_text(el, parts)
            got = "".join(parts)
            self.texts[id(el)] = got
        return got


def _raw_text(el: wt.El, out: list[str]) -> None:
    for child in el.children:
        if isinstance(child, str):
            out.append(child)
        elif child.tag not in ("script", "style", "template"):
            _raw_text(child, out)


# --- de delen -----------------------------------------------------------------------------------


def _attr_test(name: str, op: str, value: str, nocase: bool) -> Test:
    want = value.lower() if nocase else value

    def test(el: wt.El, _ctx: _Ctx) -> bool:
        if name not in el.attrs:
            return op == "!="
        got = el.attrs[name]
        if nocase:
            got = got.lower()
        if op == "":
            return True
        if op == "=":
            return got == want
        if op == "!=":
            return got != want
        if op == "~=":
            return bool(want) and want in got.split()
        if op == "|=":
            return got == want or got.startswith(want + "-")
        if op == "^=":
            return bool(want) and got.startswith(want)
        if op == "$=":
            return bool(want) and got.endswith(want)
        if op == "*=":
            return bool(want) and want in got
        return False

    return test


def _nth(arg: str) -> tuple[int, int]:
    """an+b: (a, b). Ook odd, even, 3, -n+3, 2n."""
    s = arg.strip().lower().replace(" ", "")
    if s == "odd":
        return 2, 1
    if s == "even":
        return 2, 0
    m = re.fullmatch(r"([+-]?\d*)n([+-]\d+)?", s)
    if m:
        a_text = m.group(1)
        a = -1 if a_text == "-" else 1 if a_text in ("", "+") else int(a_text)
        return a, int(m.group(2) or 0)
    if re.fullmatch(r"[+-]?\d+", s):
        return 0, int(s)
    raise SelectorError(arg)


def _nth_ok(pos: int, a: int, b: int) -> bool:
    """Klopt plaats pos (vanaf 1) met an+b voor een n >= 0?"""
    if a == 0:
        return pos == b
    n, rest = divmod(pos - b, a)
    return rest == 0 and n >= 0


def _structural(name: str, arg: str | None) -> Test:
    of_type = "of-type" in name
    last = "last" in name

    def place(el: wt.El, ctx: _Ctx) -> tuple[int, int]:
        sibs = ctx.siblings(el.parent)
        if of_type:
            sibs = [s for s in sibs if s.tag == el.tag]
        i = next((k for k, s in enumerate(sibs) if s is el), 0)
        return (len(sibs) - i, len(sibs)) if last else (i + 1, len(sibs))

    if name in ("first-child", "first-of-type", "last-child", "last-of-type"):
        return lambda el, ctx: el.parent is not None and place(el, ctx)[0] == 1
    if name in ("only-child", "only-of-type"):
        return lambda el, ctx: el.parent is not None and place(el, ctx)[1] == 1
    a, b = _nth(arg or "")

    def nth(el: wt.El, ctx: _Ctx) -> bool:
        return el.parent is not None and _nth_ok(place(el, ctx)[0], a, b)

    return nth


_HIDDEN_STYLE = re.compile(r"(display\s*:\s*none|visibility\s*:\s*hidden)", re.IGNORECASE)


def _hidden(el: wt.El) -> bool:
    node: wt.El | None = el
    while node is not None:
        a = node.attrs
        if "hidden" in a or _HIDDEN_STYLE.search(a.get("style", "")):
            return True
        if node.tag == "input" and a.get("type", "").lower() == "hidden":
            return True
        if node.tag in wt.SKIP and node.tag != "head":
            return True
        node = node.parent
    return False


_INPUTS = {"input", "select", "textarea", "button"}
_SIMPLE: dict[str, Test] = {
    "empty": lambda el, _c: (
        not any(isinstance(c, wt.El) or (isinstance(c, str) and c) for c in el.children)
    ),
    "parent": lambda el, _c: any(
        isinstance(c, wt.El) or (isinstance(c, str) and c) for c in el.children
    ),
    "root": lambda el, _c: el.tag == "html",
    "header": lambda el, _c: el.tag in ("h1", "h2", "h3", "h4", "h5", "h6"),
    "link": lambda el, _c: el.tag in ("a", "area") and "href" in el.attrs,
    "any-link": lambda el, _c: el.tag in ("a", "area") and "href" in el.attrs,
    "checked": lambda el, _c: "checked" in el.attrs or "selected" in el.attrs,
    "selected": lambda el, _c: el.tag == "option" and "selected" in el.attrs,
    "disabled": lambda el, _c: el.tag in _INPUTS | {"option"} and "disabled" in el.attrs,
    "enabled": lambda el, _c: el.tag in _INPUTS | {"option"} and "disabled" not in el.attrs,
    "input": lambda el, _c: el.tag in _INPUTS,
    "button": lambda el, _c: (
        el.tag == "button" or (el.tag == "input" and el.attrs.get("type", "").lower() == "button")
    ),
    "visible": lambda el, _c: not _hidden(el),
    "hidden": lambda el, _c: _hidden(el),
}
_STRUCTURAL = {
    "first-child", "last-child", "only-child", "nth-child", "nth-last-child", "first-of-type",
    "last-of-type", "only-of-type", "nth-of-type", "nth-last-of-type",
}  # fmt: skip
_POSITIONAL = {"eq", "first", "last", "gt", "lt", "even", "odd", "nth"}


def _int_arg(arg: str | None) -> int:
    try:
        return int((arg or "").strip())
    except ValueError as e:
        raise SelectorError(arg or "") from e


def _positional(name: str, arg: str | None) -> SetFilter:
    if name == "first":
        return lambda els, _c: els[:1]
    if name == "last":
        return lambda els, _c: els[-1:]
    if name == "even":
        return lambda els, _c: els[0::2]
    if name == "odd":
        return lambda els, _c: els[1::2]
    n = _int_arg(arg)
    if name in ("eq", "nth"):  # jQuery :nth(n) is :eq(n)

        def eq(els: list[wt.El], _c: _Ctx) -> list[wt.El]:
            i = n if n >= 0 else len(els) + n
            return [els[i]] if 0 <= i < len(els) else []

        return eq
    if name == "gt":
        return lambda els, _c: els[n + 1 :] if n >= 0 else els[max(len(els) + n + 1, 0) :]
    return lambda els, _c: els[:n] if n >= 0 else els[: max(len(els) + n, 0)]


def _starts_name(c: str, nxt: str) -> bool:
    """Begint hier een naam (een tag, of _parent_)? Niet met een cijfer."""
    if not c:
        return False
    if c == "\\" or c == "_" or c.isalpha() or ord(c) >= 0xA0:
        return True
    return c == "-" and (nxt.isalpha() or nxt in "_-")


def _parse_compound(r: _Reader, depth: int) -> Compound:
    comp = Compound()
    seen = False
    c = r.peek()
    if c == "*":
        r.pos += 1
        seen = True
    elif _starts_name(c, r.peek(1)):
        name = r.ident()
        if not name:
            raise SelectorError(r.text)
        if name == "_parent_":  # WebScraper.io: het element zelf
            comp.scope = True
        else:
            comp.tag = name.lower()
        seen = True
    while not r.done():
        c = r.peek()
        if c == "#":
            r.pos += 1
            ident = r.ident()
            if not ident:
                raise SelectorError(r.text)
            comp.filters.append(("el", _attr_test("id", "=", ident, False)))
        elif c == ".":
            r.pos += 1
            ident = r.ident()
            if not ident:
                raise SelectorError(r.text)
            comp.filters.append(("el", _attr_test("class", "~=", ident, False)))
        elif c == "[":
            r.pos += 1
            r.skip_ws()
            name = r.ident().lower()
            if not name:
                raise SelectorError(r.text)
            r.skip_ws()
            op = ""
            value = ""
            nocase = False
            if r.peek() in "=~|^$*!" and r.peek():
                if r.peek() == "=":
                    op = "="
                    r.pos += 1
                elif r.peek(1) == "=":
                    op = r.peek() + "="
                    r.pos += 2
                else:
                    raise SelectorError(r.text)
                r.skip_ws()
                if r.peek() in "\"'" and r.peek():
                    value = r.string()
                else:
                    value = r.ident()
                r.skip_ws()
                if r.peek().lower() in ("i", "s") and r.peek():
                    nocase = r.peek().lower() == "i"
                    r.pos += 1
                    r.skip_ws()
            if r.peek() != "]":
                raise SelectorError(r.text)
            r.pos += 1
            comp.filters.append(("el", _attr_test(name, op, value, nocase)))
        elif c == ":":
            r.pos += 1
            if r.peek() == ":":
                raise SelectorError(r.text)  # pseudo-elementen (::before) selecteren niets
            name = r.ident().lower()
            if not name:
                raise SelectorError(r.text)
            arg: str | None = None
            if r.peek() == "(":
                r.pos += 1
                arg = r.until_close()
            _add_pseudo(comp, name, arg, depth, r.text)
        else:
            break
        seen = True
    if not seen:
        raise SelectorError(r.text)
    return comp


def _unquote(arg: str) -> str:
    s = arg.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        return _Reader(s).string()
    return s


def _add_pseudo(comp: Compound, name: str, arg: str | None, depth: int, text: str) -> None:
    if depth > MAX_DEPTH:
        raise SelectorError(text)
    if name == "scope":
        comp.scope = True
        return
    if name in _SIMPLE:
        comp.filters.append(("el", _SIMPLE[name]))
        return
    if name in _STRUCTURAL:
        if name.startswith("nth") and arg is None:
            raise SelectorError(text)
        comp.filters.append(("el", _structural(name, arg)))
        return
    if name in _POSITIONAL:
        if name in ("eq", "gt", "lt", "nth") and arg is None:
            raise SelectorError(text)
        comp.filters.append(("set", _positional(name, arg)))
        return
    if name == "contains":
        if arg is None:
            raise SelectorError(text)
        needle = _unquote(arg)
        comp.filters.append(("el", lambda el, ctx: needle in ctx.text(el)))
        return
    if name in ("not", "is", "where", "matches", "any"):
        if arg is None:
            raise SelectorError(text)
        inner = _parse_list(arg, depth + 1)
        negate = name == "not"
        simple = all(len(cx.steps) == 1 and cx.steps[0][0] == " " for cx in inner)
        if simple and any(cx.steps[0][1].positional() for cx in inner):
            # li:not(:first): op de reeks, zoals jQuery
            def on_set(els: list[wt.El], ctx: _Ctx) -> list[wt.El]:
                hit: set[int] = set()
                for cx in inner:
                    hit.update(id(e) for e in cx.steps[0][1].apply(els, ctx))
                return [e for e in els if (id(e) in hit) != negate]

            comp.filters.append(("set", on_set))
            return

        def on_el(el: wt.El, ctx: _Ctx) -> bool:
            return any(_matches(el, cx, ctx) for cx in inner) != negate

        comp.filters.append(("el", on_el))
        return
    if name == "has":
        if arg is None:
            raise SelectorError(text)
        inner = _parse_list(arg, depth + 1)
        comp.filters.append(("el", lambda el, ctx: any(_run(cx, el, ctx) for cx in inner)))
        return
    raise SelectorError(text)


def _parse_complex(r: _Reader, depth: int) -> Complex:
    steps: list[tuple[str, Compound]] = []
    r.skip_ws()
    comb = " "
    if r.peek() in (">", "+", "~") and r.peek():
        comb = r.peek()
        r.pos += 1
        r.skip_ws()
    while True:
        steps.append((comb, _parse_compound(r, depth)))
        ws = r.skip_ws()
        c = r.peek()
        if not c or c == ",":
            break
        if c in (">", "+", "~"):
            comb = c
            r.pos += 1
            r.skip_ws()
        elif ws:
            comb = " "
        else:
            raise SelectorError(r.text)
    if any(comp.scope for _, comp in steps[1:]):
        raise SelectorError(r.text)  # :scope alleen vooraan
    return Complex(steps)


def _parse_list(text: str, depth: int) -> list[Complex]:
    r = _Reader(text)
    out: list[Complex] = []
    while True:
        out.append(_parse_complex(r, depth))
        r.skip_ws()
        if r.done():
            return out
        if r.peek() != ",":
            raise SelectorError(text)
        r.pos += 1


# --- zoeken -------------------------------------------------------------------------------------


def _descendants(el: wt.El) -> Iterator[wt.El]:
    stack = [c for c in reversed(el.children) if isinstance(c, wt.El)]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(c for c in reversed(node.children) if isinstance(c, wt.El))


def _following(el: wt.El, ctx: _Ctx) -> list[wt.El]:
    sibs = ctx.siblings(el.parent)
    i = next((k for k, s in enumerate(sibs) if s is el), len(sibs))
    return sibs[i + 1 :]


def _step(current: list[wt.El], comb: str, comp: Compound, ctx: _Ctx) -> list[wt.El]:
    """Van de elementen in current via de combinator naar de elementen die bij comp passen, in
    de volgorde van de pagina, zonder dubbels; daarna de filters op de reeks."""
    cands: list[wt.El] = []
    seen: set[int] = set()

    def add(el: wt.El) -> None:
        if id(el) not in seen and (comp.tag == "*" or el.tag == comp.tag):
            seen.add(id(el))
            cands.append(el)

    if comb == " ":
        # Een element dat onder een ander uit current zit, levert niets nieuws op
        top: wt.El | None = None
        for el in current:
            if top is not None and ctx.inside(el, top):
                continue
            top = el
            for d in _descendants(el):
                add(d)
    elif comb == ">":
        for el in current:
            for c in ctx.siblings(el):
                add(c)
    elif comb == "+":
        for el in current:
            nxt = _following(el, ctx)
            if nxt:
                add(nxt[0])
    else:  # ~
        for el in current:
            for s in _following(el, ctx):
                add(s)
    if len(current) > 1 or comb in ("+", "~"):
        cands.sort(key=ctx.index)
    return comp.apply(cands, ctx)


def _run(cx: Complex, scope: wt.El, ctx: _Ctx) -> list[wt.El]:
    steps = cx.steps
    current = [scope]
    first = steps[0][1]
    if first.scope:
        current = first.apply([scope], ctx)
        steps = steps[1:]
    for comb, comp in steps:
        if not current:
            return []
        current = _step(current, comb, comp, ctx)
    return current


def _matches(el: wt.El, cx: Complex, ctx: _Ctx) -> bool:
    """Past el bij de keten (van rechts naar links, zoals een browser); posities binnen :not()
    met een keten tellen niet."""

    def ok(node: wt.El, i: int) -> bool:
        comb, comp = cx.steps[i]
        if comp.scope and node is not ctx.scope:
            return False
        if not comp.element_ok(node, ctx):
            return False
        if i == 0:
            if comb == " " or comp.scope:
                return True
            if comb == ">":
                return node.parent is ctx.scope
            sibs = ctx.siblings(node.parent)
            k = next((j for j, s in enumerate(sibs) if s is node), 0)
            before = sibs[:k][-1:] if comb == "+" else sibs[:k]
            return any(s is ctx.scope for s in before)
        if comb == ">":
            return node.parent is not None and ok(node.parent, i - 1)
        if comb == " ":
            up = node.parent
            while up is not None:
                if ok(up, i - 1):
                    return True
                up = up.parent
            return False
        sibs = ctx.siblings(node.parent)
        k = next((j for j, s in enumerate(sibs) if s is node), 0)
        if comb == "+":
            return k > 0 and ok(sibs[k - 1], i - 1)
        return any(ok(s, i - 1) for s in sibs[:k])

    return ok(el, len(cx.steps) - 1)


@dataclass
class Query:
    """Een gecompileerde selector: select(el) geeft de treffers binnen el."""

    text: str
    css: list[Complex] | None = None
    xpath: object = None

    def select(self, root: wt.El, ctx: Context | None = None) -> list[wt.El]:
        """De treffers binnen root; geef een Context(root) mee als je vaak in dezelfde boom
        zoekt (dan telt hij de boom maar één keer)."""
        if self.xpath is not None:
            return wt.select(root, self.xpath)  # type: ignore[arg-type]
        if ctx is None or ctx.scope is not root:
            ctx = _Ctx(root)
        found: list[wt.El] = []
        seen: set[int] = set()
        for cx in self.css or []:
            for el in _run(cx, root, ctx):
                if id(el) not in seen:
                    seen.add(id(el))
                    found.append(el)
        if len(self.css or []) > 1:
            found.sort(key=ctx.index)
        return found

    def first(self, root: wt.El) -> wt.El | None:
        hits = self.select(root)
        return hits[0] if hits else None


def is_xpath(text: str) -> bool:
    t = text.strip()
    return t.lower().startswith("xpath:") or t.startswith("/") or t.startswith("(")


def compile_query(text: str) -> Query | None:
    """Een selector (CSS of XPath); leeg = None (de hele pagina of het item zelf)."""
    text = (text or "").strip()
    if not text:
        return None
    if len(text) > MAX_SELECTOR:
        raise SelectorError(text[:60])
    if is_xpath(text):
        try:
            return Query(text, xpath=wt.compile_filter(text))
        except wt.FilterError as e:
            raise SelectorError(text) from e
    return Query(text, css=_parse_list(text, 0))


Context = _Ctx


def select(root: wt.El, text: str, ctx: Context | None = None) -> list[wt.El]:
    """Kort: compileren en zoeken (leeg = het element zelf)."""
    q = compile_query(text)
    return [root] if q is None else q.select(root, ctx)
