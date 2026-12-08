"""De kennisbank van de assistent (plugin assistent, docs/assistent.md "Kennisbank").

Jonas 8-12: een eigen kennisbank over de handleiding en de uitleg, de plugins en hun
instellingen, en de eigen notities van de gebruiker. Zoeken gaat op trefwoorden (BM25), zonder
embeddingmodel: daarvoor zou Ollama op CT 151 een tweede model moeten laden, en dat mag niet
(Jonas 8-12 13:25, kaart "Trefwoorden, zonder model").

Bronnen, met wie ze ziet:
- Handleiding (iedereen): docs/aan-de-slag.md, docs/handleiding/, de apps, afspelen, passkeys.
- Uitleg (iedereen): de teksten van "Hoe werkt dit?" (plugin uitleg). Ze staan in het
  woordenboek van de web-app; de build zet ze in web/dist/kennis/uitleg.json (vite.config.ts).
- Plugins (iedereen): naam, beschrijving en waar je ze vindt; een beheerder ziet ook de
  instellingen (label en uitleg, nooit een waarde).
- Documentatie (alleen een beheerder): de andere docs/*.md en docs/runbooks/.
- Notities (per gebruiker): tekst- en markdownbestanden in de map Kennisbank (instelbaar) in
  zijn eigen bestanden, ook in submappen. Gelezen met zijn rechten: alleen zijn eigen boom.

De vaste bronnen worden één keer per proces gelezen en in stukken (passages) geknipt; de notities
bij elke vraag (een kleine cache op inhoud). BM25 telt over alles samen wat deze gebruiker mag
zien. Woorden worden licht gestemd (bestanden → bestand, taken/taak → tak) zodat meervoud en
enkelvoud elkaar vinden.
"""

from __future__ import annotations

import json
import math
import re
import threading
import unicodedata
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# --- woorden ---------------------------------------------------------------------------------

STOP = frozenset(
    """
    de het een en of maar als dan dat die dit deze er hier daar is zijn was waren wordt worden
    werd ben bent heb hebt heeft hebben had van in op aan met voor naar bij door om tot uit over
    onder tegen tussen zonder na te ook nog al niet geen wel zo heel meer veel wat wie welke waar
    wanneer hoe waarom ik je jij u hij zij ze we wij mijn jouw uw zijn haar ons onze hun hen me mij
    jou zich kan kun kunt kunnen moet moeten mag mogen wil wilt willen zal zult zullen zou zouden
    doe doet doen gaat gaan ga komt komen kom maak hoe iets niets alles elke elk ieder iemand
    stel zet vind staat staan graag even eens precies
    the a an and or of to in on for with is are be how what where do does can i my you
    """.split()
)

_VOWELS = set("aeiouy")


def _fold(text: str) -> str:
    """Kleine letters zonder accenten."""
    return "".join(
        c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)
    )


def stem(word: str) -> str:
    """Een lichte Nederlandse stemmer: meervoud en buiging eraf (afspraken → afsprak, mappen →
    map), dubbele medeklinkers en klinkers enkel, zodat taak en taken hetzelfde woord worden."""
    w = word
    if len(w) > 5 and w.endswith("heden"):
        w = w[:-5] + "heid"
    for end in ("ene", "en", "se", "s", "e"):
        if (
            w.endswith(end)
            and len(w) - len(end) >= 3
            and w[-len(end) - 1] not in _VOWELS
            and not (end in ("s", "se") and w[-len(end) - 1] == "j")
        ):
            w = w[: -len(end)]
            break
    if len(w) >= 4 and w[-1] == w[-2] and w[-1] not in _VOWELS:
        w = w[:-1]
    # Een dubbele klinker in de laatste lettergreep: taak → tak (zoals taken → tak)
    if len(w) >= 4 and w[-1] not in _VOWELS and w[-2] == w[-3] and w[-2] in "aeou":
        w = w[:-3] + w[-2] + w[-1]
    return w


def words(text: str) -> list[str]:
    """De zoekwoorden van een tekst: gestemd, zonder stopwoorden en losse letters."""
    return [stem(w) for w in re.findall(r"[a-z0-9]+", _fold(text)) if len(w) > 1 and w not in STOP]


# --- passages --------------------------------------------------------------------------------


@dataclass
class Passage:
    bron: str  # Handleiding, Uitleg, Plugin, Documentatie, Notitie
    titel: str
    tekst: str
    # Wie het mag zien: all, user (geen gast) of admin
    who: str = "all"
    # Een plugin (zijn stand komt erbij) of een bestand (het id gaat mee, voor tekst_lezen)
    plugin: str = ""
    file_id: str = ""
    # Het document waar de passage uit komt (hoogstens MAX_PER_DOC passages per document)
    doc: str = ""
    tf: Counter[str] = field(default_factory=Counter)
    size: int = 0

    def index(self) -> Passage:
        # De titel telt dubbel: een passage over "Delen" gaat over delen
        found = words(self.titel) * 2 + words(self.tekst)
        self.tf = Counter(found)
        self.size = len(found)
        return self


MAX_PASSAGE = 900
_HEADING = re.compile(r"^(#{1,4})\s+(.*)$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _plain(md: str) -> str:
    """Markdown als gewone tekst: links worden hun tekst, geen tabellen- of opmaaktekens."""
    text = _COMMENT.sub("", md)
    text = _LINK.sub(r"\1", text)
    text = re.sub(r"`{1,3}", "", text)
    text = re.sub(r"\*\*|__", "", text)
    text = re.sub(r"^\s*\|?[-:| ]+\|[-:| ]*$", "", text, flags=re.M)  # |---|---|
    text = text.replace("|", " ")
    return re.sub(r"[ \t]+", " ", text)


def _chunks(text: str, limit: int = MAX_PASSAGE) -> list[str]:
    """Tekst in stukken van hoogstens limit tekens, op een lege regel of een regel."""
    out: list[str] = []
    cur = ""
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block:
            continue
        while len(block) > limit:
            cut = block.rfind("\n", 0, limit)
            cut = cut if cut > limit // 3 else block.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if cur:
                out.append(cur)
                cur = ""
            out.append(block[:cut].strip())
            block = block[cut:].strip()
        if cur and len(cur) + len(block) + 2 > limit:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n\n{block}" if cur else block
    if cur:
        out.append(cur)
    return out


def markdown(md: str, doc_title: str, bron: str, who: str) -> list[Passage]:
    """Een markdown-document in passages: per kop, lange stukken gesplitst."""
    out: list[Passage] = []
    title = doc_title
    heading = ""
    lines: list[str] = []

    def flush() -> None:
        body = _plain("\n".join(lines)).strip()
        if body:
            name = f"{title}: {heading}" if heading and heading != title else title
            out.extend(Passage(bron, name, part, who, doc=title) for part in _chunks(body))
        lines.clear()

    for line in md.splitlines():
        m = _HEADING.match(line)
        if m:
            flush()
            if len(m.group(1)) == 1 and not out and not heading:
                title = _plain(m.group(2)).strip() or doc_title
                heading = ""
            else:
                heading = _plain(m.group(2)).strip()
            continue
        lines.append(line)
    flush()
    return out


# --- de vaste bronnen --------------------------------------------------------------------------

# Voor iedereen (docs/aan-de-slag.md: "voor wie een account krijgt, geen technische kennis")
MANUAL = ("aan-de-slag.md", "handleiding-apps.md", "passkeys.md", "media/afspelen.md")
# Niet in de kennisbank: het bouwplan en de lijst met ideeën
SKIP_DOCS = ("stappenplan.md", "backlog-tools.md")
MENU = {
    "start": "Start",
    "bestanden": "Bestanden",
    "communicatie": "Communicatie",
    "media": "Media",
    "camera": "Camera's",
    "thuis": "Thuis",
    "studio": "Studio",
    "tools": "Tools",
    "browser": "Browser",
    "systeem": "Beheer",
}


def docs_dir() -> Path | None:
    """docs/ naast de app (het image: /srv/docs, Dockerfile) of in de repository."""
    here = Path(__file__).resolve()
    for d in (here.parents[1] / "docs", here.parents[2] / "docs"):
        if (d / "aan-de-slag.md").is_file():
            return d
    return None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def doc_passages(root: Path | None) -> list[Passage]:
    if root is None:
        return []
    out: list[Passage] = []
    manual = [root / m for m in MANUAL] + sorted((root / "handleiding").glob("*.md"))
    for path in manual:
        if path.is_file():
            out += markdown(_read(path), path.stem, "Handleiding", "all")
    for path in sorted(root.glob("*.md")) + sorted((root / "runbooks").glob("*.md")):
        rel = path.relative_to(root).as_posix()
        if rel in MANUAL or rel in SKIP_DOCS or path.name == "README.md":
            continue
        out += markdown(_read(path), path.stem, "Documentatie", "admin")
    return out


def uitleg_passages(path: Path | None) -> list[Passage]:
    """De teksten van "Hoe werkt dit?" (web/dist/kennis/uitleg.json): per onderwerp wat het is
    en hoe het werkt, en apart waar je het instelt en wat je doet als het niet werkt."""
    if path is None or not path.is_file():
        return []
    try:
        topics = json.loads(_read(path)).get("nl") or {}
    except ValueError:
        return []
    out: list[Passage] = []
    for topic in topics.values():
        if not isinstance(topic, dict):
            continue
        name = str(topic.get("title") or "")
        what, how = str(topic.get("what") or ""), str(topic.get("how") or "")
        where, trouble = str(topic.get("where") or ""), str(topic.get("trouble") or "")
        if what or how:
            out.append(Passage("Uitleg", name, f"{what}\nHoe het werkt:\n{how}".strip(), doc=name))
        if where or trouble:
            text = f"Instellen en nakijken: {where}\nAls het niet werkt:\n{trouble}".strip()
            out.append(Passage("Uitleg", f"{name}: instellen en problemen", text, doc=name))
    return out


def plugin_passages() -> list[Passage]:
    """Elke plugin: wat hij doet en waar je hem vindt; voor een beheerder ook de instellingen
    (label en uitleg, nooit een waarde of geheim)."""
    from app.plugins import catalog

    out: list[Passage] = []
    for p in catalog.PLUGINS:
        where = MENU.get(p.menu, p.menu.capitalize())
        text = f"{p.description}\nTe vinden in het menu: {where}. Aan of uit: Beheer → Plugins."
        out.append(Passage("Plugin", p.name, text, "all", plugin=p.id, doc=p.id))
        opts = [
            f"- {o.label}: {o.help}" if o.help else f"- {o.label}"
            for o in getattr(p, "options", ())
        ]
        if opts:
            text = "Instellingen (Beheer → Plugins → " + p.name + "):\n" + "\n".join(opts)
            out.append(
                Passage("Plugin", f"{p.name}: instellingen", text, "admin", plugin=p.id, doc=p.id)
            )
    return out


@dataclass
class Corpus:
    passages: list[Passage]
    df: Counter[str]
    total: int

    @classmethod
    def of(cls, passages: Iterable[Passage]) -> Corpus:
        found = [p if p.tf else p.index() for p in passages]
        df: Counter[str] = Counter()
        for p in found:
            df.update(p.tf.keys())
        return cls(found, df, sum(p.size for p in found))


_STATIC: dict[tuple[str, str], dict[str, Corpus]] = {}


def static(docs: Path | None, uitleg: Path | None) -> dict[str, Corpus]:
    """De vaste bronnen per rol (user, admin), één keer per proces (een gast krijgt de
    assistent niet)."""
    key = (str(docs), str(uitleg))
    found = _STATIC.get(key)
    if found is None:
        every = doc_passages(docs) + uitleg_passages(uitleg) + plugin_passages()
        found = {
            "user": Corpus.of(p for p in every if p.who in ("all", "user")),
            "admin": Corpus.of(every),
        }
        _STATIC.clear()
        _STATIC[key] = found
    return found


# --- de notities van de gebruiker --------------------------------------------------------------

DEFAULT_FOLDER = "Kennisbank"
NOTE_TYPES = (".md", ".txt", ".markdown", ".text")
MAX_NOTE_BYTES = 200_000
MAX_NOTES = 300
_NOTES: OrderedDict[tuple[str, str], list[Passage]] = OrderedDict()
_NOTES_LOCK = threading.Lock()  # gelezen in de threads van anyio, door elkaar


def note_passages(
    file_id: str, blob_id: str, name: str, read: Callable[[], bytes]
) -> list[Passage]:
    """Een notitie in passages. Onthouden op inhoud: dezelfde blob wordt niet opnieuw gelezen
    of geknipt (read() alleen als het nodig is)."""
    key = (file_id, blob_id)
    with _NOTES_LOCK:
        hit = _NOTES.get(key)
        if hit is not None:
            _NOTES.move_to_end(key)
            return hit
    text = read()[:MAX_NOTE_BYTES].decode("utf-8", errors="replace")
    title = name.rsplit(".", 1)[0] or name
    found = markdown(text, title, "Notitie", "user") if text.strip() else []
    for p in found:
        p.file_id = file_id
        p.index()
    with _NOTES_LOCK:
        _NOTES[key] = found
        while len(_NOTES) > 2000:
            _NOTES.popitem(last=False)
    return found


def is_note(name: str, size: int) -> bool:
    return name.lower().endswith(NOTE_TYPES) and size <= MAX_NOTE_BYTES


# --- zoeken -------------------------------------------------------------------------------------

K1 = 1.2
B = 0.75
# Niet meer dan zoveel passages uit één document: liever een tweede bron dan vier keer dezelfde
MAX_PER_DOC = 2


def search(
    query: str, corpus: Corpus, notes: list[Passage], n: int = 4
) -> list[tuple[float, Passage]]:
    """BM25 over de vaste bronnen en de notities samen."""
    terms = list(dict.fromkeys(words(query)))
    if not terms:
        return []
    extra: Counter[str] = Counter()
    for p in notes:
        extra.update(p.tf.keys())
    docs = len(corpus.passages) + len(notes)
    if not docs:
        return []
    avg = max(1.0, (corpus.total + sum(p.size for p in notes)) / docs)
    idf = {}
    for t in terms:
        df = corpus.df[t] + extra[t]
        idf[t] = math.log(1 + (docs - df + 0.5) / (df + 0.5))
    scored: list[tuple[float, Passage]] = []
    for p in (*corpus.passages, *notes):
        s = 0.0
        for t in terms:
            f = p.tf.get(t)
            if f:
                s += idf[t] * f * (K1 + 1) / (f + K1 * (1 - B + B * p.size / avg))
        if s > 0:
            scored.append((s, p))
    scored.sort(key=lambda x: -x[0])
    out: list[tuple[float, Passage]] = []
    per_doc: Counter[tuple[str, str]] = Counter()
    for s, p in scored:
        key = (p.bron, p.file_id or p.doc or p.titel)
        if per_doc[key] < MAX_PER_DOC:
            per_doc[key] += 1
            out.append((s, p))
            if len(out) == n:
                break
    return out


def snippet(text: str, query: str, limit: int) -> str:
    """Het stuk van de passage met de meeste zoekwoorden, hoogstens limit tekens."""
    text = text.strip()
    if len(text) <= limit:
        return text
    terms = set(words(query))
    parts = [s.strip() for s in re.split(r"(?<=[.!?:])\s+|\n+", text) if s.strip()]
    best, best_score = 0, -1
    for i in range(len(parts)):
        size, score = 0, 0
        for part in parts[i:]:
            if size + len(part) > limit and size:
                break
            size += len(part) + 1
            score += sum(1 for w in words(part) if w in terms)
        if score > best_score:
            best, best_score = i, score
    out = ""
    for part in parts[best:]:
        if len(out) + len(part) + 1 > limit:
            break
        out = f"{out} {part}" if out else part
    out = out or text[:limit]
    return ("… " if best else "") + out + (" …" if len(out) < len(text) else "")


def render(
    query: str,
    found: list[tuple[float, Passage]],
    on: set[str],
    folder: tuple[str, str] | None,
    folder_name: str,
    max_chars: int,
) -> str:
    """Het antwoord voor het model, als gewone tekst."""
    if found:
        lines = [f'Gevonden in de kennisbank voor "{query}":']
    else:
        lines = [
            f'Niets gevonden in de kennisbank voor "{query}". Probeer andere of minder woorden.'
        ]
    room = max(300, max_chars - 250)
    each = max(250, room // max(1, len(found)) - 60)
    for i, (_, p) in enumerate(found, 1):
        head = f"[{i}] {p.bron}: {p.titel}"
        if p.plugin:
            head += " (staat aan)" if p.plugin in on else " (staat uit)"
        if p.file_id:
            head += f" (bestand {p.file_id})"
        lines += ["", head, snippet(p.tekst, query, each)]
    lines.append("")
    if folder:
        lines.append(f"Eigen notities: map {folder_name} ({folder[0]}), {folder[1]}.")
    else:
        lines.append(
            f"Eigen notities: een map {folder_name} in Mijn bestanden (tekst- en markdownbestanden)"
            " doorzoek ik ook; die is er nog niet."
        )
    out = "\n".join(lines)
    return out if len(out) <= max_chars else out[: max_chars - 1] + "…"


def folder_name(state: dict[str, dict[str, Any]]) -> str:
    """De naam van de map met notities (instelling kennis_map van de plugin)."""
    from app import plugins

    name = str(plugins.options_of(state, "assistent").get("kennis_map") or "").strip()
    return name or DEFAULT_FOLDER
