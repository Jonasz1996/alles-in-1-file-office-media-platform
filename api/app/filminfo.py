"""Film- en serie-info (plugin filminfo, docs/filminfo.md): makers, acteurs met foto, trailer,
tagline, studio en meer bij een gekoppelde film of serie, uit TMDB.

- Alleen voor een film of serie die gekoppeld is aan TMDB (ids["tmdb"]), in een bibliotheek die
  online mag en met een werkende TMDB-sleutel. Anders: None (de pagina toont niets extra).
- Opgehaald bij het openen van de pagina, niet bij het scannen: geen migratie, geen extra
  verkeer voor wie de plugin uit heeft. Eén antwoord per (soort, id, taal) blijft 6 uur in het
  geheugen (hooguit CACHE_MAX).
- Foto's van acteurs gaan zoals de posters via http.py en art.store (opnieuw gecodeerd, WebP),
  maar in de tijdelijke map (24 uur) met een adres dat 12 uur geldig is. De browser praat nooit
  rechtstreeks met TMDB; de trailer is alleen een link naar YouTube.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import OrderedDict
from typing import Any

from app import errors
from app.arr.facts import tmdb_number
from app.config import Settings
from app.media import items as media_items
from app.media.library import get_seen
from app.media.providers import art, http, secrets, tmdb
from app.media.providers.base import ProviderAuth, ProviderRate, ProviderUnavailable
from app.models import MediaShow

log = logging.getLogger(__name__)

CACHE_TTL = 6 * 3600.0
CACHE_MAX = 500
PHOTOS = 12
_cache: OrderedDict[tuple[str, str, str], tuple[float, dict[str, Any]]] = OrderedDict()
_lock = asyncio.Lock()


def clear() -> None:
    """Voor tests: de cache leeg."""
    _cache.clear()


def _cached(key: tuple[str, str, str], now: float) -> dict[str, Any] | None:
    hit = _cache.get(key)
    if hit is None or hit[0] < now:
        _cache.pop(key, None)
        return None
    _cache.move_to_end(key)
    return hit[1]


def _remember(key: tuple[str, str, str], value: dict[str, Any], now: float) -> None:
    _cache[key] = (now + CACHE_TTL, value)
    _cache.move_to_end(key)
    while len(_cache) > CACHE_MAX:
        _cache.popitem(last=False)


async def _photos(settings: Settings, cast: list[dict[str, Any]]) -> None:
    """De foto's van de eerste acteurs als WebP in art-tmp; `photo` wordt een ondertekend adres
    (12 uur) of None."""
    wanted = [(i, c["photo"]) for i, c in enumerate(cast[:PHOTOS]) if c.get("photo")]
    for c in cast:
        c["photo"] = None

    async def fetch(path: str) -> bytes | None:
        address = tmdb.image_url(settings, "profile", path)
        if address is None:
            return None
        try:
            return (await http.get_image(tmdb.NAME, address)).body
        except (http.NotFound, ProviderRate, ProviderUnavailable, ProviderAuth):
            return None
        except Exception:  # noqa: BLE001 - een foto mag de pagina nooit breken
            log.info("filminfo: foto niet opgehaald", exc_info=True)
            return None

    bodies = await asyncio.gather(*(fetch(p) for _, p in wanted))
    got = [(i, b) for (i, _), b in zip(wanted, bodies, strict=True) if b]
    if not got:
        return
    try:
        shas = await art.store(settings, [b for _, b in got], tmp=True)
    except Exception:  # noqa: BLE001
        log.info("filminfo: foto's niet omgezet", exc_info=True)
        return
    key = art.url_key(settings)
    exp = art.expiry()
    for (i, _), sha in zip(got, shas, strict=True):
        if sha:
            cast[i]["photo"] = art.url(key, sha, "w256", exp)


async def fetch(settings: Settings, kind: str, number: str, lang: str) -> dict[str, Any] | None:
    """De info van TMDB (met cache), of None als TMDB niet werkt of het ding niet kent."""
    key = (kind, number, lang)
    now = time.monotonic()
    hit = _cached(key, now)
    if hit is not None:
        return hit
    provider = tmdb.provider()
    if not isinstance(provider, tmdb.Tmdb):
        return None
    try:
        info = await provider.extras(kind, int(number), lang)
    except (ProviderAuth, http.NotFound, ProviderRate, ProviderUnavailable):
        # Een kapotte sleutel ziet de scanner ook (en zet hem dicht); hier niets extra

        return None
    await _photos(settings, info["cast"])
    info["kind"] = kind
    info["tmdb"] = number
    async with _lock:
        _remember(key, info, time.monotonic())
    return info


async def _online(session, settings: Settings, library) -> bool:
    if library is None or not library.online or library.kind not in ("movies", "shows"):
        return False
    await secrets.load(session, settings)
    return secrets.usable()


async def for_item(reader: media_items.Reader, settings: Settings, node_id: uuid.UUID):
    """Info bij een film (een aflevering: die van de serie)."""
    item, _node, seen = await media_items.visible_item(reader, node_id)
    if item.kind == "episode" and item.show_id is not None:
        return await for_show(reader, settings, item.show_id)
    if item.kind != "movie" or item.extra is not None:
        return None
    number = tmdb_number(item.ids)
    if number is None or not await _online(reader.session, settings, seen.library):
        return None
    return await fetch(settings, "movie", number, seen.library.language)


async def for_show(reader: media_items.Reader, settings: Settings, show_id: uuid.UUID):
    show = await reader.session.get(MediaShow, show_id)
    if show is None:
        raise errors.fail(404, "not_found", "Niet gevonden")
    seen = await get_seen(reader.session, reader.user, show.library_id)
    number = tmdb_number(show.ids)
    if number is None or not await _online(reader.session, settings, seen.library):
        return None
    return await fetch(settings, "tv", number, seen.library.language)
