"""Namen van mappen en bestanden (de naamgeving van Readarr), en Bestanden ordenen.

Drie sjablonen in de instellingen: de map van de schrijver (`{Schrijver}`), de map van het boek
(`{Titel} ({Jaar})`) en de naam van een e-book (`{Titel} - {Schrijver}`). Stukjes: {Schrijver}
{Titel} {Jaar} {Reeks} {Deel} {Taal} {ISBN}, ook in het Engels ({Author} {Title} {Year} {Series}
{Part} {Language}). Een leeg stukje laat geen lege haakjes of losse streepjes achter:
"{Titel} ({Jaar})" zonder jaar is "Titel".

`plan` (zuiver) zegt per boek wat er moet gebeuren om het netjes te zetten: welke map of welk
bestand naar welke plek en welke naam. `apply` (in `manage`) doet het met de gewone
bestandsfuncties, als de eigenaar van de bibliotheek.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.boeken import formats

ALIASES = {
    "Author": "Schrijver",
    "Title": "Titel",
    "Year": "Jaar",
    "Series": "Reeks",
    "Part": "Deel",
    "Language": "Taal",
}
_TOKEN = re.compile(r"\{([A-Za-z]+)\}")
_EMPTY_GROUP = re.compile(r"[\(\[\{]\s*[\)\]\}]")
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def safe(name: str, fallback: str = "Onbekend") -> str:
    """Een geldige naam voor een map of bestand: zonder tekens die niet mogen, zonder punt of
    spatie aan het eind, hooguit 180 tekens."""
    name = _BAD.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return name[:180].strip(" .") or fallback


def render(template: str, values: dict[str, str | None]) -> str:
    """Het sjabloon ingevuld; lege groepjes en losse scheidingstekens weg."""

    def one(m: re.Match[str]) -> str:
        key = ALIASES.get(m.group(1), m.group(1))
        return (values.get(key) or "").strip()

    out = _TOKEN.sub(one, template)
    for _ in range(3):
        out = _EMPTY_GROUP.sub("", out)
    out = re.sub(r"\s+", " ", out).strip()
    # "Titel - " of " - Titel" of "Titel -  - Schrijver": een streepje zonder iets ernaast
    out = re.sub(r"(\s[-–]\s*)+$", "", out)
    out = re.sub(r"^([-–]\s*)+", "", out)
    out = re.sub(r"\s[-–]\s+[-–]\s", " - ", out)
    return out.strip(" -–.,") or ""


def values_of(book, author) -> dict[str, str | None]:
    """De stukjes van een boek en zijn schrijver."""
    return {
        "Schrijver": author.name if author is not None else None,
        "Titel": book.title,
        "Jaar": str(book.year) if book.year else None,
        "Reeks": book.series,
        "Deel": book.series_pos,
        "Taal": book.language,
        "ISBN": book.isbn,
    }


def author_dir(author, conf) -> str:
    return safe(render(conf.author_folder, {"Schrijver": author.name}) or author.name)


def book_dir(book, author, conf) -> str:
    return safe(render(conf.book_folder, values_of(book, author)) or book.title)


def file_stem(book, author, conf) -> str:
    return safe(render(conf.file_name, values_of(book, author)) or book.title)


# --- ordenen: wat er moet gebeuren -------------------------------------------------------------


@dataclass
class Move:
    """Eén stap: een knoop (map of bestand) naar een andere plek en/of naam. parent: de mappen
    onder de hoofdmap waar hij in moet ([] = de hoofdmap zelf)."""

    node_id: object
    old: str  # het pad nu, relatief aan de hoofdmap
    new: str  # het pad straks
    parent: list[str]
    name: str
    dir: bool


def plan(book, author, entries, conf) -> list[Move]:
    """Wat er moet gebeuren om dit boek op zijn plek te zetten (zuiver):

    - een map van het boek (`Schrijver/Titel (Jaar)/…`): de map zelf naar de goede naam onder de
      goede schrijver; de e-books erin (één per formaat) krijgen de naam van het sjabloon;
    - een los bestand (in de map van de schrijver of de hoofdmap): naar een eigen map van het
      boek, met de naam van het sjabloon (een luisterboek houdt zijn naam);
    - meerdere entries van hetzelfde boek (bv. een e-book los en een luisterboek in een map):
      alles komt in dezelfde map.
    Luisterboeken houden de namen van hun bestanden (hoofdstukken, CD-mappen)."""
    moves: list[Move] = []
    target_author = author_dir(author, conf)
    target_book = book_dir(book, author, conf)
    stem = file_stem(book, author, conf)
    used: set[str] = set()
    dirs = [e for e in entries if e.dir]
    loose = [e for e in entries if not e.dir]
    # De eerste map van het boek wordt de map; de rest gaat erin
    main = dirs[0] if dirs else None
    if main is not None:
        new = f"{target_author}/{target_book}"
        if main.path != new:
            moves.append(Move(main.node_id, main.path, new, [target_author], target_book, True))
        for f in main.files:
            used.add(f.name.casefold())
        for f in main.files:
            if f.kind != "ebook" or "/" in (f.rel or f.name):
                continue  # luisterboeken en e-books in een submap houden hun naam
            name = _unique(f"{stem}.{f.format}", used - {f.name.casefold()})
            if f.name != name:
                used.discard(f.name.casefold())
                used.add(name.casefold())
                moves.append(
                    Move(f.id, f"{new}/{f.name}", f"{new}/{name}", [target_author, target_book],
                         name, False)
                )  # fmt: skip
    for e in dirs[1:]:
        # Een tweede map van hetzelfde boek (bv. het luisterboek apart): als submap erin
        name = _unique(e.name, used)
        moves.append(
            Move(e.node_id, e.path, f"{target_author}/{target_book}/{name}",
                 [target_author, target_book], name, True)
        )  # fmt: skip
    for e in loose:
        f = e.files[0]
        name = _unique(f"{stem}.{f.format}", used) if f.kind == "ebook" else _unique(f.name, used)
        new = f"{target_author}/{target_book}/{name}"
        if e.path != new:
            moves.append(Move(e.node_id, e.path, new, [target_author, target_book], name, False))
    return moves


def _unique(name: str, used: set[str]) -> str:
    """Twee bestanden met dezelfde naam (twee epubs): de tweede krijgt " (2)"."""
    key = name.casefold()
    if key not in used:
        used.add(key)
        return name
    stem, dot, ext = name.rpartition(".")
    n = 2
    while True:
        candidate = f"{stem} ({n}).{ext}" if dot else f"{name} ({n})"
        if candidate.casefold() not in used:
            used.add(candidate.casefold())
            return candidate
        n += 1


def kind_ok(name: str) -> bool:
    return formats.kind_of(name) is not None
