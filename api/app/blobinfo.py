"""Opslag per bestand (plugin `blobinfo`, Jonas 7-12: "aparte blobs duidelijk weergeven en
onderscheiden, hoe groot ze zijn en hoeveel kopieën, bij Bestanden zelf").

Een bestand wijst naar één blob (de inhoud, op haar SHA-256, app/storage.py); elke eerdere versie
naar nog een. Dezelfde inhoud staat maar één keer op de schijf, hoeveel bestanden er ook naar
wijzen. Hier: welke blobs een bestand (of alles onder een map) gebruikt, hoe groot, waar ze
staan en met hoeveel kopieën (app/blobsplit.py: blobs/ = de standaard van het cluster,
blobs-r1/ tot blobs-r3/ = een eigen aantal per bibliotheek, blobs-media/ = 2 van fase 11).

Zonder PLATFORM_BLOB_SPLIT weet het platform het aantal kopieën niet (dat bepaalt de opslag
zelf): dan is copies None. Het aantal verwijzingen over alle gebruikers heen (ref_count) zien
alleen beheerders: anders verraadt het dat iemand anders dezelfde inhoud heeft.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.config import Settings
from app.storage import COPIES, BlobStore

FOLDER_MAX = 200  # een map: hooguit zoveel blobs in de lijst (de grootste eerst)


def place_of(blobs: BlobStore, sha: str) -> tuple[str, int | None, bool]:
    """(map, kopieën volgens die map, op de NAS) van deze inhoud. Blokkerend (stat op de
    schijf): in een thread aanroepen. map: "blobs", "blobs-r2", "blobs-media" of "" (weg)."""
    main = blobs.main_path(sha)
    spots: list[tuple[Path, str, int | None]] = [(main, blobs.root.name, None)]
    spots += [(blobs.copies_path(sha, n), blobs.copies_dir(n).name, n) for n in COPIES]
    spots.append((blobs.media_path(sha), blobs.media.name, 2))
    for path, name, copies in spots:
        if path.is_symlink():
            return name, 1, True
        if path.exists():
            return name, copies, False
    return "", None, False


def copies_of(settings: Settings, folder: str, own: int | None) -> int | None:
    """Het aantal kopieën: dat van de map, of de standaard van het cluster voor blobs/. Zonder
    blob_split weet het platform het niet (None)."""
    if not folder:
        return 0
    if own is not None:
        return own
    return settings.blob_default_copies if settings.blob_split else None


def describe(settings: Settings, blobs: BlobStore, sha: str) -> dict[str, Any]:
    folder, own, nas = place_of(blobs, sha)
    return {"place": folder, "copies": copies_of(settings, folder, own), "nas": nas}
