"""Websites volgen (plugin `websites`, docs/websites.md; vervangt changedetection.io).

Een gebruiker volgt websites. De server haalt elke website om de zoveel minuten op, maakt er
tekst van (app/websites_text.py: de hele pagina of alleen een deel via een CSS-selector of
XPath) en bewaart een snapshot als die tekst anders is dan de vorige. Bij een wijziging: een
melding (soort "website"; met de plugins ntfy en mail ook daar) en een live gebeurtenis.

- Tabellen web_watch en web_snapshot (migratie 0046). Per website hoogstens KEEP snapshots.
- De taak `loop` (alleen als de plugin aan staat) kijkt elke ROUND_S seconden welke websites aan
  de beurt zijn. In het cluster draait ze op elke node: een website wordt eerst "geclaimd" (een
  UPDATE op next_check_at met de oude waarde in de WHERE), zodat er maar één node ophaalt.
- API-sleutel per gebruiker (setting "websites_keys": sha256 om te zoeken, de sleutel zelf
  versleuteld om hem op de pagina voor de Chrome-extensie te tonen). Alleen voor de routes onder
  /websites/api/v1/ (compatibel met de extensie van changedetection.io).
- Plugin-optie `alleen_internet`: dan weigert de server adressen in het eigen netwerk (ook na
  een doorverwijzing).
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import re
import secrets
import socket
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, notify
from app import websites_text as wt
from app.config import Settings
from app.db import get_engine
from app.media.providers.secrets import seal, unseal
from app.models import Setting, User, WebSnapshot, WebWatch

log = logging.getLogger("platform.websites")
PLUGIN = "websites"
KEYS = "websites_keys"
ROUND_S = 20.0
PER_ROUND = 20
PARALLEL = 4
TIMEOUT = 30.0
MAX_BYTES = 5 * 1024 * 1024
MAX_TEXT = 1024 * 1024
KEEP = 100
MAX_WATCHES = 500
MIN_INTERVAL = 5
MAX_INTERVAL = 7 * 24 * 60
DEFAULT_INTERVAL = 60
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)
URL = re.compile(r"^https?://[^\s/]+[^\s]*$", re.IGNORECASE)


class WatchError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def now() -> datetime:
    return datetime.now(UTC)


def aware(at: datetime | None) -> datetime | None:
    """SQLite geeft tijden zonder tijdzone terug; ze zijn UTC."""
    if at is not None and at.tzinfo is None:
        return at.replace(tzinfo=UTC)
    return at


def clean_url(url: str) -> str:
    url = (url or "").strip()
    if not URL.match(url) or len(url) > 2000:
        raise WatchError("url")
    return url


def clean_interval(minutes: int | None) -> int:
    if minutes is None:
        return DEFAULT_INTERVAL
    return max(MIN_INTERVAL, min(MAX_INTERVAL, int(minutes)))


def check_filter(text: str) -> str:
    text = (text or "").strip()[:1000]
    try:
        wt.compile_filter(text)
    except wt.FilterError as e:
        raise WatchError("filter") from e
    return text


def tag_id(user_id: uuid.UUID, tag: str) -> str:
    """Een vaste uuid per label (de extensie verwacht labels met een uuid)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"websites:{user_id}:{tag}"))


def public(w: WebWatch, changes: int | None = None) -> dict[str, Any]:
    changed, seen = aware(w.last_changed_at), aware(w.seen_at)
    return {
        "id": str(w.id),
        "url": w.url,
        "title": w.title,
        "tag": w.tag,
        "interval_min": w.interval_min,
        "filter": w.filter,
        "ignore": w.ignore,
        "notify": w.notify,
        "paused": w.paused,
        "created_at": aware(w.created_at).isoformat() if w.created_at else None,
        "last_checked_at": aware(w.last_checked_at).isoformat() if w.last_checked_at else None,
        "last_changed_at": changed.isoformat() if changed else None,
        "last_error": w.last_error,
        "unseen": bool(changed and (seen is None or seen < changed)),
        "changes": changes,
    }


# --- websites -----------------------------------------------------------------------------------


async def create(session: AsyncSession, user_id: uuid.UUID, data: dict[str, Any]) -> WebWatch:
    count = len(
        (await session.scalars(select(WebWatch.id).where(WebWatch.user_id == user_id))).all()
    )
    if count >= MAX_WATCHES:
        raise WatchError("too_many")
    w = WebWatch(
        user_id=user_id,
        url=clean_url(data["url"]),
        title=(data.get("title") or "").strip()[:300],
        tag=(data.get("tag") or "").strip()[:100],
        interval_min=clean_interval(data.get("interval_min")),
        filter=check_filter(data.get("filter") or ""),
        ignore=(data.get("ignore") or "")[:5000],
        notify=bool(data.get("notify", True)),
        paused=False,
        created_at=now(),
        next_check_at=now(),
    )
    session.add(w)
    await session.commit()
    return w


async def own(session: AsyncSession, user_id: uuid.UUID, watch_id: uuid.UUID) -> WebWatch:
    w = await session.get(WebWatch, watch_id)
    if w is None or w.user_id != user_id:
        raise WatchError("not_found")
    return w


async def change(session: AsyncSession, w: WebWatch, data: dict[str, Any]) -> WebWatch:
    if "url" in data and data["url"] is not None:
        w.url = clean_url(data["url"])
    if data.get("title") is not None:
        w.title = data["title"].strip()[:300]
    if data.get("tag") is not None:
        w.tag = data["tag"].strip()[:100]
    if data.get("interval_min") is not None:
        w.interval_min = clean_interval(data["interval_min"])
        w.next_check_at = min(aware(w.next_check_at), now() + timedelta(minutes=w.interval_min))
    if data.get("filter") is not None:
        w.filter = check_filter(data["filter"])
    if data.get("ignore") is not None:
        w.ignore = data["ignore"][:5000]
    if data.get("notify") is not None:
        w.notify = bool(data["notify"])
    if data.get("paused") is not None:
        w.paused = bool(data["paused"])
    await session.commit()
    return w


# --- ophalen ------------------------------------------------------------------------------------


def _private(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def _charset(content_type: str, head: bytes) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    if not m:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", head[:4096], re.IGNORECASE)
        if m:
            return m.group(1).decode("ascii", "replace")
        return "utf-8"
    return m.group(1)


@dataclass
class Fetched:
    text: str
    ctype: str
    url: str  # het adres na de doorverwijzingen


async def fetch_page(
    url: str,
    internet_only: bool = False,
    *,
    method: str = "GET",
    content: str | None = None,
    headers: dict[str, str] | None = None,
) -> Fetched:
    """Eén pagina ophalen (ook voor de webscraper, app/scraper.py: met een eigen methode, inhoud
    en kopteksten zoals Cookie of Authorization). WatchError: unreachable, status_<n>, too_big,
    private, kind."""

    async def guard(request: httpx.Request) -> None:
        if internet_only and await asyncio.to_thread(_private, request.url.host):
            raise WatchError("private")

    sent = {"User-Agent": USER_AGENT, "Accept-Language": "nl,en;q=0.8"}
    if content is not None and content.lstrip()[:1] in ("{", "["):
        sent["Content-Type"] = "application/json"
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT,
            follow_redirects=True,
            max_redirects=10,
            headers={**sent, **(headers or {})},
            event_hooks={"request": [guard]},
        ) as client:
            async with client.stream(method, url, content=content) as r:
                if r.status_code >= 400:
                    raise WatchError(f"status_{r.status_code}")
                ctype = r.headers.get("content-type", "")
                main = ctype.split(";")[0].strip().lower()
                if main and not (main.startswith("text/") or "json" in main or "xml" in main):
                    raise WatchError("kind")
                chunks: list[bytes] = []
                size = 0
                async for chunk in r.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise WatchError("too_big")
                    chunks.append(chunk)
                final = str(r.url)
    except httpx.HTTPError as e:
        raise WatchError("unreachable") from e
    raw = b"".join(chunks)
    charset = _charset(ctype, raw)
    try:
        return Fetched(raw.decode(charset, errors="replace"), ctype, final)
    except LookupError:
        return Fetched(raw.decode("utf-8", errors="replace"), ctype, final)


async def fetch(url: str, internet_only: bool = False) -> tuple[str, str]:
    """(inhoud als tekst, content-type). WatchError: zie fetch_page."""
    page = await fetch_page(url, internet_only)
    return page.text, page.ctype


async def latest(session: AsyncSession, watch_id: uuid.UUID) -> WebSnapshot | None:
    return await session.scalar(
        select(WebSnapshot)
        .where(WebSnapshot.watch_id == watch_id)
        .order_by(WebSnapshot.at.desc())
        .limit(1)
    )


async def check(session: AsyncSession, w: WebWatch, internet_only: bool = False) -> bool:
    """Eén website ophalen en vergelijken. True als er een nieuwe snapshot is (ook de eerste).
    Een fout komt in last_error; de volgende ronde opnieuw."""
    at = now()
    url, flt, ignore = w.url, w.filter, w.ignore
    try:
        body, ctype = await fetch(url, internet_only)
        page = wt.to_text(body, ctype, flt)
        if not page.matched:
            raise WatchError("filter_empty")
    except WatchError as e:
        w.last_checked_at, w.last_error = at, e.code
        await session.commit()
        return False
    except Exception:  # noqa: BLE001 - een rare pagina breekt de ronde niet
        log.exception("websites: %s niet te lezen", url)
        w.last_checked_at, w.last_error = at, "parse"
        await session.commit()
        return False
    text = wt.drop_ignored(page.text, ignore)[:MAX_TEXT]
    digest = hashlib.sha256(text.encode()).hexdigest()
    w.last_checked_at, w.last_error = at, None
    if not w.title and page.title:
        w.title = page.title
    prev = await latest(session, w.id)
    if prev is not None and prev.sha256 == digest:
        await session.commit()
        return False
    session.add(WebSnapshot(watch_id=w.id, at=at, sha256=digest, text=text))
    first = prev is None
    if not first:
        w.last_changed_at = at
    await session.commit()
    await _trim(session, w.id)
    if not first:
        events.publish([w.user_id], "websites", {"id": str(w.id)})
        if w.notify:
            await notify.add(
                session,
                [w.user_id],
                "website",
                {"title": w.title or w.url, "url": w.url},
                link=f"/websites/edit/{w.id}",
            )
    return True


async def _trim(session: AsyncSession, watch_id: uuid.UUID) -> None:
    cutoff = await session.scalar(
        select(WebSnapshot.at)
        .where(WebSnapshot.watch_id == watch_id)
        .order_by(WebSnapshot.at.desc())
        .offset(KEEP)
        .limit(1)
    )
    if cutoff is not None:
        await session.execute(
            delete(WebSnapshot).where(WebSnapshot.watch_id == watch_id, WebSnapshot.at <= cutoff)
        )
        await session.commit()


async def claim(session: AsyncSession, w: WebWatch) -> bool:
    """Deze website voor deze node: next_check_at vooruit, alleen als niemand het net deed."""
    old = w.next_check_at
    new = now() + timedelta(minutes=w.interval_min)
    r = await session.execute(
        update(WebWatch)
        .where(WebWatch.id == w.id, WebWatch.next_check_at == old)
        .values(next_check_at=new)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    return r.rowcount == 1


async def due(session: AsyncSession) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(WebWatch.id)
        .where(WebWatch.paused.is_(False), WebWatch.next_check_at <= now())
        .order_by(WebWatch.next_check_at)
        .limit(PER_ROUND)
    )
    return list(rows.all())


def internet_only() -> bool:
    from app import plugins

    return bool(plugins.options_of(plugins.current(), PLUGIN).get("alleen_internet"))


async def run_round(settings: Settings) -> int:
    """Eén ronde: de websites die aan de beurt zijn. Het aantal dat gecontroleerd werd."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        ids = await due(session)
    if not ids:
        return 0
    only = internet_only()
    gate = asyncio.Semaphore(PARALLEL)
    done = 0

    async def one(watch_id: uuid.UUID) -> None:
        nonlocal done
        async with gate, maker() as session:
            w = await session.get(WebWatch, watch_id)
            if w is None or w.paused or not await claim(session, w):
                return
            await check(session, w, only)
            done += 1

    await asyncio.gather(*(one(i) for i in ids))
    return done


async def loop(settings: Settings) -> None:
    """De taak van de plugin."""
    await asyncio.sleep(5)
    while True:
        try:
            await run_round(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("websites: ronde mislukt")
        await asyncio.sleep(ROUND_S)


# --- API-sleutel (Chrome-extensie) --------------------------------------------------------------


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


async def _keys(session: AsyncSession) -> tuple[Setting | None, dict[str, dict]]:
    row = await session.get(Setting, KEYS, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return row, {k: dict(v) for k, v in value.items() if isinstance(v, dict)}


async def api_key(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, renew: bool = False
) -> str:
    """De sleutel van deze gebruiker; de eerste keer (of met renew) een nieuwe."""
    row, everyone = await _keys(session)
    mine = everyone.get(str(user_id))
    if mine and not renew:
        key = unseal(settings, f"websites:{user_id}", mine.get("key"))
        if key:
            return key
    key = secrets.token_hex(16)
    everyone[str(user_id)] = {"hash": _hash(key), "key": seal(settings, f"websites:{user_id}", key)}
    if row is None:
        session.add(Setting(key=KEYS, value=everyone))
    else:
        row.value = everyone
    await session.commit()
    return key


async def user_by_key(session: AsyncSession, key: str) -> User | None:
    if not key or len(key) > 200:
        return None
    _, everyone = await _keys(session)
    digest = _hash(key.strip())
    for user_id, entry in everyone.items():
        if secrets.compare_digest(str(entry.get("hash") or ""), digest):
            user = await session.get(User, uuid.UUID(user_id))
            if user is None or user.disabled_at is not None or user.role == "guest":
                return None
            return user
    return None


def host_of(url: str) -> str:
    return urlsplit(url).hostname or url
