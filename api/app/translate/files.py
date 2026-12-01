"""Bestanden vertalen met behoud van de vorm. Alleen de tekst gaat naar de motor:

- txt, md: per alinea (lege regels blijven staan; in md blijven codeblokken onvertaald);
- srt, vtt: alleen de tekstregels van elke ondertitel; nummers, tijden en lege regels blijven.

Elke functie splitst in stukken (`segments`) en zet de vertaling terug (`rebuild`), zodat de
motor alles in een paar verzoeken krijgt.
"""

from __future__ import annotations

import re

KINDS = ("txt", "md", "srt", "vtt")
TIMING = re.compile(r"^\s*\d{1,2}:\d{2}(:\d{2})?[.,]\d{3}\s*-->")


def kind_of(name: str) -> str | None:
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return ext if ext in KINDS else None


def decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def segments(kind: str, text: str) -> tuple[list[str], list[tuple[int, str]]]:
    """(de te vertalen stukken, het sjabloon): per regel van het resultaat ofwel (-1, vaste
    tekst) ofwel (index, voorvoegsel) waar de vertaling van stuk index komt."""
    lines = text.replace("\r\n", "\n").split("\n")
    parts: list[str] = []
    template: list[tuple[int, str]] = []
    if kind in ("srt", "vtt"):
        i = 0
        while i < len(lines):
            line = lines[i]
            if TIMING.match(line):
                template.append((-1, line))
                block = []
                i += 1
                while i < len(lines) and lines[i].strip():
                    block.append(lines[i])
                    i += 1
                if block:
                    parts.append("\n".join(block))
                    template.append((len(parts) - 1, ""))
                continue
            template.append((-1, line))
            i += 1
        return parts, template
    # txt en md: per alinea (opeenvolgende niet-lege regels), codeblokken in md niet
    fence = False
    block: list[str] = []

    def flush() -> None:
        if block:
            parts.append("\n".join(block))
            template.append((len(parts) - 1, ""))
            block.clear()

    for line in lines:
        if kind == "md" and line.lstrip().startswith("```"):
            flush()
            fence = not fence
            template.append((-1, line))
            continue
        if fence or not line.strip():
            flush()
            template.append((-1, line))
            continue
        block.append(line)
    flush()
    return parts, template


def rebuild(template: list[tuple[int, str]], translated: list[str]) -> str:
    out = []
    for index, fixed in template:
        out.append(fixed if index < 0 else fixed + translated[index])
    return "\n".join(out)
