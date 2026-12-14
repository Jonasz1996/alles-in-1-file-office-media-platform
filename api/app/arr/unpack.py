"""Archieven in een download uitpakken vóór de import (bug 7 van 6/12: van 10 gedownloade films
werden er 8 herkend; releases komen vaak als rar in volumes, of als zip of 7z).

`unpack(source)` zoekt in de map van een klare download naar archieven (rar, ook in volumes:
`.part01.rar`/`.part02.rar` of `.rar` met `.r00`, `.r01`, ...; 7z; zip) en pakt alleen video's,
ondertitels en NFO's uit naar `<source>/_uitgepakt/<archief>/`. Een tweede keer: niets (een
markering per archief). Een kapot of versleuteld archief wordt overgeslagen (gelogd); er wordt
nooit iets buiten `_uitgepakt` geschreven (namen uit het archief worden opgeschoond) en nooit meer
dan er vrij is, met een marge.
"""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path

from app import libarchive
from app.media import classify

log = logging.getLogger("platform.arr.unpack")

OUT = "_uitgepakt"
MARGIN = 2 * 1024**3  # altijd zoveel vrij laten
WANTED = classify.VIDEO | classify.SUBTITLES | classify.IMAGE_SUBTITLES | classify.NFO
_PART = re.compile(r"^(?P<base>.+)\.part(?P<n>\d+)\.rar$", re.IGNORECASE)
_OLD_VOL = re.compile(r"^(?P<base>.+)\.r(?P<n>\d{2,3})$", re.IGNORECASE)
_SAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def archives(files: list[Path]) -> list[list[Path]]:
    """Per archief de volumes in volgorde (het eerste volume eerst)."""
    by_name = {f.name.lower(): f for f in files}
    out: list[list[Path]] = []
    parts: dict[tuple[Path, str], list[tuple[int, Path]]] = {}
    for f in files:
        m = _PART.match(f.name)
        if m:
            parts.setdefault((f.parent, m["base"].lower()), []).append((int(m["n"]), f))
    for (_, _), vols in parts.items():
        out.append([f for _, f in sorted(vols)])
    for f in files:
        name = f.name.lower()
        ext = classify.extension(name)
        if ext == "rar" and not _PART.match(f.name):
            base = f.name[: -len(".rar")]
            olds = []
            for g in files:
                m = _OLD_VOL.match(g.name)
                if g.parent == f.parent and m and m["base"].lower() == base.lower():
                    olds.append((int(m["n"]), g))
            out.append([f] + [g for _, g in sorted(olds)])
        elif ext in ("7z", "zip") and name in by_name:
            out.append([f])
    return out


def _clean(name: str) -> str:
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".", "..")]
    leaf = _SAFE.sub("_", parts[-1]).strip() if parts else ""
    return leaf[:200]


def unpack(source: Path) -> int:
    """Pakt de archieven in source uit (zie boven); geeft het aantal nieuwe bestanden."""
    if not source.is_dir() or source.is_symlink() or not libarchive.available():
        return 0
    files = [
        f
        for f in source.rglob("*")
        if f.is_file() and not f.is_symlink() and OUT not in f.relative_to(source).parts
    ]
    made = 0
    for volumes in archives(files):
        first = volumes[0]
        target = source / OUT / (_clean(first.stem) or "archief")
        done = target / ".klaar"
        if done.exists():
            continue
        target.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(target).free
        budget = [free - MARGIN]
        new: list[Path] = []

        def entry(e: libarchive.Entry, data, target=target, budget=budget, new=new) -> None:
            if not e.is_file:
                return
            name = _clean(e.name)
            if not name or classify.extension(name) not in WANTED:
                return
            if e.size > budget[0]:
                raise libarchive.ArchiveError("te weinig vrije ruimte")
            dest = target / name
            tmp = target / f".{name}.deel"
            with open(tmp, "wb") as out:
                while block := data.read():
                    budget[0] -= len(block)
                    if budget[0] < 0:
                        raise libarchive.ArchiveError("te weinig vrije ruimte")
                    out.write(block)
            tmp.replace(dest)
            new.append(dest)

        try:
            libarchive.read(volumes if len(volumes) > 1 else first, entry, zip_too=True)
        except libarchive.ArchiveError as exc:
            log.warning("uitpakken: %s overgeslagen (%s)", first.name, exc)
            for f in target.glob(".*.deel"):
                f.unlink(missing_ok=True)
            continue
        done.write_text("\n".join(p.name for p in new) + "\n")
        made += len(new)
        log.info("uitpakken: %s gaf %d bestand(en)", first.name, len(new))
    return made
