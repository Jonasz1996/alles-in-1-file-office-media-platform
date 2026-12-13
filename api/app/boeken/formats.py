"""Bestandssoorten, releasenamen en de keuze van een release voor een boek (zoals `arr.score` voor
films, maar dan voor e-books en luisterboeken).

Een release past bij een boek als zijn naam de titel bevat (of een andere titel van het boek) en,
bij een korte titel, ook de achternaam van de schrijver. Een verzameling ("Complete collection",
"10 boeken", "box set") past nooit: die zou een hele reeks in de map van één boek zetten. Het
formaat komt uit de naam (epub, m4b, …); de categorie van de site (luisterboek of boek) telt mee.
Een release in een andere taal dan de gekozen talen valt af. Daarna wint het eerste formaat uit
de lijst van de instellingen, dan de taal, dan de seeders.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

EBOOK = ("epub", "kepub", "azw3", "azw", "mobi", "pdf", "fb2", "djvu", "cbz", "cbr", "lit", "rtf")
AUDIO = ("m4b", "mp3", "m4a", "flac", "ogg", "opus", "aac", "wma", "wav")
COVER_STEMS = ("cover", "folder", "front", "poster", "book")
COVER_EXT = (".jpg", ".jpeg", ".png", ".webp")
DEFAULT_EBOOK = ("epub", "azw3", "mobi", "pdf")
DEFAULT_AUDIO = ("m4b", "mp3", "m4a", "flac")
FORMATS = ("ebook", "audiobook")
WANTS = ("ebook", "audiobook", "both")

# Taalcodes: twee letters (instellingen, releasenamen) en de drie van MARC (Open Library)
MARC = {"nl": "dut", "en": "eng", "de": "ger", "fr": "fre", "es": "spa", "it": "ita"}
# Een taal in een releasenaam: een heel woord (overal), of een korte code in hoofdletters of
# tussen haken ([NL], (eng)). "en" en "de" in een gewone titel zijn dus geen taal.
LANG_LONG = {
    "nl": ("dutch", "nederlands", "vlaams", "flemish"),
    "en": ("english",),
    "de": ("german", "deutsch"),
    "fr": ("french", "francais"),
    "es": ("spanish", "espanol", "castellano"),
    "it": ("italian", "italiano"),
}
LANG_SHORT = {
    "nl": ("NL", "DUT", "NLD"),
    "en": ("EN", "ENG"),
    "de": ("DE", "GER", "DEU"),
    "fr": ("FR", "FRE", "FRA"),
    "es": ("ES", "SPA", "ESP"),
    "it": ("IT", "ITA"),
}

PACK = re.compile(
    r"(?i)\b(complete|collection|collected|verzameld\w*|box ?set|boxset|omnibus|anthology|"
    r"bundel|bundle|pack|megapack|reeks|series|serie|\d+\s*(?:books?|boeken|novels?|titles?)|"
    r"books?\s*\d+\s*[-–]\s*\d+|vol(?:ume)?s?\.?\s*\d+\s*[-–]\s*\d+)\b"
)
AUDIO_WORDS = re.compile(r"(?i)\b(audio ?book|luisterboek|audioboek|h[oö]rbuch|unabridged|"
                         r"narrated|read by|voorgelezen)\b")  # fmt: skip
FORMAT_WORD = re.compile(r"(?i)(?<![a-z0-9])(" + "|".join(EBOOK + AUDIO) + r")(?![a-z0-9])")


def ext_of(name: str) -> str:
    stem, dot, ext = name.lower().rpartition(".")
    return ext if dot and stem else ""


def kind_of(name: str) -> str | None:
    """ebook, audiobook of None (iets anders) op de extensie van een bestand."""
    ext = ext_of(name)
    if ext in EBOOK:
        return "ebook"
    if ext in AUDIO:
        return "audiobook"
    return None


def is_cover(name: str) -> bool:
    low = name.lower()
    stem, dot, ext = low.rpartition(".")
    return bool(dot) and f".{ext}" in COVER_EXT and stem in COVER_STEMS


def squash(text: str | None) -> str:
    """Om te vergelijken: zonder accenten, leestekens en hoofdletters; & is and."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower().replace("&", "and")
    return re.sub(r"[^a-z0-9]+", "", text)


def words(text: str | None) -> str:
    """Kleine letters zonder accenten, met spaties tussen de woorden (voor taal en formaat)."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " " + re.sub(r"[^a-z0-9]+", " ", text).strip() + " "


def surname(name: str) -> str:
    """De achternaam: het laatste woord ("Terry Pratchett"), of wat voor de komma staat
    ("Pratchett, Terry")."""
    name = name.strip()
    if "," in name:
        return name.split(",", 1)[0].strip()
    parts = name.split()
    return parts[-1] if parts else ""


def clean_title(title: str) -> str:
    """De titel zonder ondertitel na een dubbelpunt (releases laten die vaak weg)."""
    main = re.split(r"\s*[:–—]\s+", title.strip(), maxsplit=1)[0]
    return main if len(squash(main)) >= 3 else title.strip()


# --- releasenamen ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Release:
    title: str
    format: str | None  # epub, m4b, … (None: de naam zegt het niet)
    audio: bool  # een luisterboek (formaat, woord of categorie)
    languages: frozenset[str]  # talen die de naam noemt (nl, en, …)
    pack: bool


def languages_in(name: str, ignore: str = "") -> frozenset[str]:
    """De talen die een releasenaam noemt. ignore: een titel waarin zo'n code gewoon een woord
    is ("IT" van Stephen King): die codes tellen dan niet."""
    tokens = set(words(name).split())
    skip = {w.upper() for w in words(ignore).split()}
    found: set[str] = set()
    for code, longs in LANG_LONG.items():
        if any(w in tokens for w in longs):
            found.add(code)
    for code, shorts in LANG_SHORT.items():
        for short in shorts:
            if short in skip:
                continue
            if re.search(rf"(?<![A-Za-z0-9]){short}(?![A-Za-z0-9])", name) or re.search(
                rf"(?i)[\[(]\s*{short}\s*[\])]", name
            ):
                found.add(code)
                break
    return frozenset(found)


def parse(title: str, categories: tuple[str, ...] = (), book_title: str = "") -> Release:
    fmt_match = [m.group(1).lower() for m in FORMAT_WORD.finditer(title)]
    fmt = fmt_match[0] if fmt_match else None
    cats = " ".join(categories).lower()
    audio = (
        (fmt in AUDIO)
        or bool(AUDIO_WORDS.search(title))
        or "audiobook" in cats
        or "luisterboek" in cats
        or ("audio" in cats and "book" in cats)
    )
    if audio and fmt in EBOOK:
        # "Titel [epub + mp3]": het eerste audioformaat telt
        fmt = next((f for f in fmt_match if f in AUDIO), None)
    return Release(
        title=title,
        format=fmt,
        audio=audio,
        languages=languages_in(title, book_title),
        pack=bool(PACK.search(title)),
    )


# --- passen en kiezen -------------------------------------------------------------------------


@dataclass(frozen=True)
class Want:
    """Wat er gezocht wordt: één boek in één formaat."""

    title: str
    author: str
    format: str  # ebook | audiobook
    alt_titles: tuple[str, ...] = ()
    language: str | None = None  # MARC (dut, eng) van het boek, als bekend


@dataclass
class Prefs:
    """De instellingen die het kiezen bepalen (app/boeken/settings.py): het kwaliteitsprofiel
    (formaten in volgorde), het releaseprofiel (moet, mag niet, voorkeur) en de grootte."""

    languages: tuple[str, ...] = ("nl", "en")
    ebook_formats: tuple[str, ...] = DEFAULT_EBOOK
    audio_formats: tuple[str, ...] = DEFAULT_AUDIO
    min_seeders: int = 1
    must_contain: tuple[str, ...] = ()
    must_not_contain: tuple[str, ...] = ()
    preferred: tuple[str, ...] = ()
    max_ebook: int = 400 * 1024**2
    max_audio: int = 12 * 1024**3
    prefer_usenet: bool = False


@dataclass(frozen=True)
class Candidate:
    id: str  # guid
    title: str
    size: int
    seeders: int
    categories: tuple[str, ...] = ()
    usenet: bool = False  # een NZB: geen seeders


@dataclass
class Verdict:
    candidate: Candidate
    release: Release
    score: int
    reasons: list[str] = field(default_factory=list)  # leeg: mag

    @property
    def ok(self) -> bool:
        return not self.reasons


MAX_SIZE = {"ebook": 400 * 1024**2, "audiobook": 12 * 1024**3}
MIN_SIZE = {"ebook": 5 * 1024, "audiobook": 2 * 1024**2}
PREFERRED_SCORE = 150  # per voorkeurwoord; het formaat (1000 per plek) weegt altijd zwaarder
PREFERRED_MAX = 450
USENET_SCORE = 300


def term_in(term: str, title: str) -> bool:
    """Staat een woord uit het releaseprofiel in de naam? Zonder hoofdletters en accenten, als
    heel woord ("retail" niet in "retailer"); /…/ is een reguliere expressie (hoofdletters maken
    niet uit)."""
    term = term.strip()
    if len(term) > 2 and term.startswith("/") and term.endswith("/"):
        try:
            return re.search(term[1:-1], title, re.IGNORECASE) is not None
        except re.error:
            return False
    needle = words(term).strip()
    return bool(needle) and f" {needle} " in words(title)


def rank(fmt: str | None, order: tuple[str, ...]) -> int:
    """De plek van een formaat in de volgorde (0 = het beste); onbekend achteraan."""
    return order.index(fmt) if fmt in order else len(order)


def fits(want: Want, name: str) -> bool:
    """Past de naam bij het boek? De titel (zonder ondertitel) of een andere titel moet erin
    staan; een korte titel (minder dan 8 tekens) alleen met de achternaam erbij."""
    found = squash(name)
    if not found:
        return False
    titles = {squash(clean_title(t)) for t in (want.title, *want.alt_titles)} | {
        squash(t) for t in (want.title, *want.alt_titles)
    }
    titles.discard("")
    hit = next((t for t in sorted(titles, key=len, reverse=True) if t in found), None)
    if hit is None:
        return False
    if len(hit) < 8:
        last = squash(surname(want.author))
        return bool(last) and last in found
    return True


def judge(
    want: Want,
    candidate: Candidate,
    prefs: Prefs,
    blocked: set[str] = frozenset(),
    better_than: int | None = None,
) -> Verdict:
    """Mag deze release, en hoe goed is hij? better_than: een upgrade (cutoff van Readarr): het
    formaat moet beter zijn dan die plek in de volgorde (wat er nu staat)."""
    release = parse(candidate.title, candidate.categories, " ".join((want.title, *want.alt_titles)))
    reasons: list[str] = []
    order = prefs.audio_formats if want.format == "audiobook" else prefs.ebook_formats
    if candidate.id in blocked:
        reasons.append("blocked")
    if not fits(want, candidate.title):
        reasons.append("title")
    title_words = squash(want.title)
    if release.pack and not PACK.search(want.title) and "collection" not in title_words:
        reasons.append("pack")
    if want.format == "audiobook" and not release.audio:
        reasons.append("not_audio")
    if want.format == "ebook" and release.audio:
        reasons.append("audio")
    if release.format and release.format not in order:
        reasons.append("format")
    if better_than is not None and rank(release.format, order) >= better_than:
        reasons.append("not_better")
    langs = set(prefs.languages)
    if release.languages and langs and not (release.languages & langs):
        reasons.append("language")
    if not candidate.usenet and candidate.seeders < prefs.min_seeders:
        reasons.append("seeders")
    if prefs.must_contain and not any(term_in(t, candidate.title) for t in prefs.must_contain):
        reasons.append("required")
    if any(term_in(t, candidate.title) for t in prefs.must_not_contain):
        reasons.append("ignored")
    largest = prefs.max_audio if want.format == "audiobook" else prefs.max_ebook
    if candidate.size and candidate.size > largest:
        reasons.append("too_large")
    if candidate.size and candidate.size < MIN_SIZE[want.format]:
        reasons.append("too_small")
    # Het formaat: het eerste uit de lijst het hoogst; onbekend (de naam zegt niets) het laagst
    place = len(order) - order.index(release.format) if release.format in order else 0
    score = place * 1000
    book_lang = next((c for c, m in MARC.items() if m == want.language), None)
    if book_lang and book_lang in release.languages:
        score += 400
    elif prefs.languages and prefs.languages[0] in release.languages:
        score += 200
    bonus = sum(PREFERRED_SCORE for t in prefs.preferred if term_in(t, candidate.title))
    score += min(bonus, PREFERRED_MAX)
    if candidate.usenet and prefs.prefer_usenet:
        score += USENET_SCORE
    score += min(candidate.seeders, 200)
    return Verdict(candidate, release, score, reasons)


def choose(
    want: Want,
    candidates: list[Candidate],
    prefs: Prefs,
    blocked: set[str] = frozenset(),
    better_than: int | None = None,
) -> tuple[Verdict | None, list[Verdict]]:
    """De beste release (of None) en alle oordelen, de beste eerst."""
    verdicts = [judge(want, c, prefs, blocked, better_than) for c in candidates]
    verdicts.sort(key=lambda v: (v.ok, v.score, v.candidate.seeders), reverse=True)
    best = next((v for v in verdicts if v.ok), None)
    return best, verdicts


def quality_of(release: Release, want_format: str) -> str:
    """Wat er in de geschiedenis staat: het formaat, of "?" als de naam het niet zegt."""
    if release.format:
        return release.format
    return "audio" if want_format == "audiobook" else "?"
