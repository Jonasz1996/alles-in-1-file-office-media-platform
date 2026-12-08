"""Webscraper (plugin webscraper, docs/webscraper.md; vervangt Harvester).

Een gebruiker maakt opdrachten: adressen, de items op de pagina en de velden per item
(app/scraper_extract.py, bovenop de selectors van Websites volgen). Een run haalt elke pagina op
(ook de volgende pagina's), bewaart wat hij vond (scrape_item, één rij per sleutel) en ziet zo
wat er nieuw is, wat veranderde en wat verdween. Daarna:
- de detailpagina's van nieuwe of gewijzigde items, als de opdracht een link-veld volgt;
- een melding (soort "scrape"; met de plugins ntfy en mail ook daar), een webhook en een live
  gebeurtenis "webscraper";
- de feed (RSS en JSON Feed, met een geheime sleutel) en de export (CSV, JSON) tonen het
  resultaat.

- Tabellen scrape_job, scrape_item, scrape_run (migratie 0054).
- De taak `loop` kijkt elke ROUND_S seconden welke opdrachten aan de beurt zijn. Een run neemt
  eerst het slot running_at (een UPDATE met de oude waarde in de WHERE): zo draait een opdracht
  nooit twee keer tegelijk, ook niet in het cluster of met de knop "Nu ophalen".
- Tijdens het ophalen staat er geen databank-transactie open: eerst alle pagina's, dan in één
  keer bewaren, dan de detailpagina's.
- Kopteksten (Cookie, Authorization) staan versleuteld in de databank.
- Plugin-optie `alleen_internet`: dan weigert de server adressen in het eigen netwerk (ook voor
  de webhook).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from collections.abc import Coroutine
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import events, notify
from app import scraper_extract as sx
from app import scraper_sitemap as sm
from app import websites as ws
from app.config import Settings
from app.db import get_engine
from app.media.providers.secrets import seal, unseal
from app.models import ScrapeItem, ScrapeJob, ScrapeRun

log = logging.getLogger("platform.webscraper")
PLUGIN = "webscraper"
ROUND_S = 30.0
PER_ROUND = 10
PARALLEL = 2
MAX_JOBS = 200
MAX_URLS = 20
MAX_PAGES = 50
MAX_ITEMS_RUN = 5000
MAX_DETAIL = 50  # detailpagina's per run; de rest de volgende run
KEEP_RUNS = 50
DEFAULT_KEEP = 1000
MIN_KEEP, MAX_KEEP = 10, 20000
MIN_INTERVAL = 15
MAX_INTERVAL = 7 * 24 * 60
MAX_DELAY_MS = 60000
MAX_BODY = 20000
MAX_HEADERS = 20
WEBHOOK_TIMEOUT = 15.0
WEBHOOK_ITEMS = 200
STALE = timedelta(minutes=30)  # een slot ouder dan dit is van een node die stopte
HEARTBEAT = 300.0  # s: zolang een run loopt, blijft zijn slot vers (een sitemap duurt soms lang)
NOTIFY = ("none", "new", "all")
SOURCES = (*sx.SOURCES, "sitemap")
METHODS = ("GET", "POST")
HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,100}$")
FORBIDDEN_HEADERS = {"host", "content-length", "transfer-encoding", "connection"}
_tasks: set[asyncio.Task] = set()


class ScrapeError(Exception):
    def __init__(self, code: str, about: str = ""):
        super().__init__(code)
        self.code = code
        self.about = about


def now() -> datetime:
    return datetime.now(UTC)


aware = ws.aware


def iso(at: datetime | None) -> str | None:
    at = aware(at)
    return at.isoformat() if at else None


# --- de opdracht --------------------------------------------------------------------------------


def clean_urls(raw: Any, limit: int = MAX_URLS) -> list[str]:
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, list):
        raise ScrapeError("urls")
    out: list[str] = []
    for value in raw:
        url = str(value or "").strip()
        if not url:
            continue
        if len(url) > 2000 or not ws.URL.match(url):
            raise ScrapeError("url", url[:100])
        if url not in out:
            out.append(url)
    if not out or len(out) > limit:
        raise ScrapeError("urls")
    return out


def clean_headers(raw: Any) -> dict[str, str]:
    """{naam: waarde} uit een lijst [{name, value}], een object of regels "Naam: waarde"."""
    pairs: list[tuple[str, str]] = []
    if isinstance(raw, str):
        for line in raw.splitlines():
            if line.strip():
                name, sep, value = line.partition(":")
                if not sep:
                    raise ScrapeError("headers", line[:60])
                pairs.append((name, value))
    elif isinstance(raw, dict):
        pairs = [(str(k), str(v)) for k, v in raw.items()]
    elif isinstance(raw, list):
        for entry in raw:
            if not isinstance(entry, dict):
                raise ScrapeError("headers")
            pairs.append((str(entry.get("name") or ""), str(entry.get("value") or "")))
    elif raw is not None:
        raise ScrapeError("headers")
    out: dict[str, str] = {}
    for name, value in pairs:
        name, value = name.strip(), value.strip()
        if not name and not value:
            continue
        if (
            not HEADER_NAME.match(name)
            or name.lower() in FORBIDDEN_HEADERS
            or len(value) > 4000
            or any(c in value for c in "\r\n\x00")
        ):
            raise ScrapeError("headers", name[:60])
        out[name] = value
    if len(out) > MAX_HEADERS:
        raise ScrapeError("headers")
    return out


def _seal_name(user_id: uuid.UUID) -> str:
    return f"webscraper:{user_id}"


def headers_of(settings: Settings, job: ScrapeJob) -> dict[str, str]:
    if not job.headers:
        return {}
    raw = unseal(settings, _seal_name(job.user_id), job.headers)
    try:
        value = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in value.items()} if isinstance(value, dict) else {}


def spec_of(job: ScrapeJob) -> sx.Spec:
    if job.source == "sitemap":  # de selectors staan in de sitemap (scraper_sitemap.py)
        return sx.Spec(source="sitemap")
    return sx.make_spec(job.source, job.item, job.fields, job.next)


def detail_spec(job: ScrapeJob) -> list[sx.Field]:
    if not job.detail_field:
        return []
    return sx.clean_fields(job.detail_fields or [], job.source, allow_empty=True)


def _int(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


def apply(job: ScrapeJob, data: dict[str, Any], settings: Settings) -> None:
    """Wat er in data staat op de opdracht zetten en het geheel nakijken (ScrapeError of
    sx.SpecError). De velden worden in een vaste vorm bewaard."""
    if "name" in data:
        name = str(data["name"] or "").strip()[:200]
        if not name:
            raise ScrapeError("name")
        job.name = name
    if "urls" in data:
        sitemap = (data.get("source") or job.source) == "sitemap"  # tot 500 start-adressen
        job.urls = clean_urls(data["urls"], sm.MAX_START_URLS if sitemap else MAX_URLS)
    if "source" in data:
        if data["source"] not in SOURCES:
            raise ScrapeError("source")
        job.source = data["source"]
    if "method" in data:
        method = str(data["method"] or "GET").upper()
        if method not in METHODS:
            raise ScrapeError("method")
        job.method = method
    if "body" in data:
        job.body = str(data["body"] or "")[:MAX_BODY]
    if "headers" in data:
        headers = clean_headers(data["headers"])
        job.headers = (
            seal(settings, _seal_name(job.user_id), json.dumps(headers)) if headers else None
        )
    for key in ("item", "next"):
        if key in data:
            setattr(job, key, str(data[key] or "").strip()[: sx.MAX_SELECTOR])
    if "fields" in data:
        job.fields = data["fields"] if isinstance(data["fields"], list) else []
    if "max_pages" in data:
        top = sm.MAX_PAGES if job.source == "sitemap" else MAX_PAGES
        job.max_pages = _int(data["max_pages"], 1, top, 1)
    if "detail_field" in data:
        job.detail_field = str(data["detail_field"] or "").strip()[:60]
    if "detail_fields" in data:
        job.detail_fields = data["detail_fields"] if isinstance(data["detail_fields"], list) else []
    if "delay_ms" in data:
        job.delay_ms = _int(data["delay_ms"], 0, MAX_DELAY_MS, 1000)
    if "interval_min" in data:
        minutes = data["interval_min"]
        job.interval_min = None if not minutes else _int(minutes, MIN_INTERVAL, MAX_INTERVAL, 60)
        if job.interval_min is None:
            job.next_run_at = None
        else:
            soon = now() + timedelta(minutes=job.interval_min)
            current = aware(job.next_run_at)
            job.next_run_at = min(current, soon) if current else now()
    if "notify" in data:
        if data["notify"] not in NOTIFY:
            raise ScrapeError("notify")
        job.notify = data["notify"]
    if "webhook" in data:
        hook = str(data["webhook"] or "").strip()
        if hook and (len(hook) > 2000 or not ws.URL.match(hook)):
            raise ScrapeError("webhook")
        job.webhook = hook
    if "keep" in data:
        job.keep = _int(data["keep"], MIN_KEEP, MAX_KEEP, DEFAULT_KEEP)
    if "paused" in data:
        job.paused = bool(data["paused"])
    if job.source == "sitemap":
        # Een sitemap zoals WebScraper.io: de selectors in fields, de rest doet de sitemap
        job.fields = sm.stored(sm.clean(job.fields))
        job.item, job.next, job.detail_field, job.detail_fields = "", "", "", []
        job.method, job.body = "GET", ""
        job.updated_at = now()
        return
    job.max_pages = min(job.max_pages or 1, MAX_PAGES)
    spec = spec_of(job)
    job.fields = [f.public() for f in spec.fields]
    if job.detail_field and job.detail_field not in {f.name for f in spec.fields}:
        raise ScrapeError("detail_field", job.detail_field)
    job.detail_fields = [f.public() for f in detail_spec(job)] if job.detail_field else []
    job.updated_at = now()


async def create(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, data: dict[str, Any]
) -> ScrapeJob:
    count = await session.scalar(
        select(func.count()).select_from(ScrapeJob).where(ScrapeJob.user_id == user_id)
    )
    if (count or 0) >= MAX_JOBS:
        raise ScrapeError("too_many")
    job = ScrapeJob(
        id=uuid.uuid4(),
        user_id=user_id,
        name="",
        urls=[],
        source="html",
        method="GET",
        body="",
        item="",
        fields=[],
        next="",
        max_pages=1,
        detail_field="",
        detail_fields=[],
        delay_ms=1000,
        interval_min=None,
        notify="new",
        webhook="",
        keep=DEFAULT_KEEP,
        paused=False,
        created_at=now(),
        updated_at=now(),
        last_new=0,
    )
    apply(job, {"name": data.get("name") or "", "urls": data.get("urls") or [], **data}, settings)
    session.add(job)
    await session.commit()
    return job


async def own(session: AsyncSession, user_id: uuid.UUID, job_id: uuid.UUID) -> ScrapeJob:
    job = await session.get(ScrapeJob, job_id)
    if job is None or job.user_id != user_id:
        raise ScrapeError("not_found")
    return job


def definition(job: ScrapeJob) -> dict[str, Any]:
    """De opzet van een opdracht, zonder kopteksten, sleutels of resultaten (exporteren)."""
    return {
        "name": job.name,
        "urls": list(job.urls or []),
        "source": job.source,
        "method": job.method,
        "body": job.body,
        "item": job.item,
        "fields": list(job.fields or []),
        "next": job.next,
        "max_pages": job.max_pages,
        "detail_field": job.detail_field,
        "detail_fields": list(job.detail_fields or []),
        "delay_ms": job.delay_ms,
        "interval_min": job.interval_min,
        "notify": job.notify,
        "webhook": job.webhook,
        "keep": job.keep,
    }


def running(job: ScrapeJob) -> bool:
    at = aware(job.running_at)
    return bool(at and at > now() - STALE)


def public(
    job: ScrapeJob,
    items: int = 0,
    unseen: int = 0,
    settings: Settings | None = None,
) -> dict[str, Any]:
    out = {
        "id": str(job.id),
        **definition(job),
        "paused": job.paused,
        "feed": bool(job.feed_key),
        "created_at": iso(job.created_at),
        "updated_at": iso(job.updated_at),
        "next_run_at": iso(job.next_run_at),
        "running": running(job),
        "last_run_at": iso(job.last_run_at),
        "last_ok_at": iso(job.last_ok_at),
        "last_status": job.last_status,
        "last_error": job.last_error,
        "last_new": job.last_new,
        "seen_at": iso(job.seen_at),
        "items": items,
        "unseen": unseen,
    }
    if settings is not None:
        out["headers"] = [{"name": k, "value": v} for k, v in headers_of(settings, job).items()]
    return out


async def counts(session: AsyncSession, jobs: list[ScrapeJob]) -> dict[uuid.UUID, tuple[int, int]]:
    """Per opdracht (aantal items, aantal nieuw sinds seen_at)."""
    if not jobs:
        return {}
    ids = [j.id for j in jobs]
    total = dict(
        (
            await session.execute(
                select(ScrapeItem.job_id, func.count())
                .where(ScrapeItem.job_id.in_(ids))
                .group_by(ScrapeItem.job_id)
            )
        ).all()
    )
    unseen = dict(
        (
            await session.execute(
                select(ScrapeItem.job_id, func.count())
                .join(ScrapeJob, ScrapeJob.id == ScrapeItem.job_id)
                .where(
                    ScrapeItem.job_id.in_(ids),
                    or_(ScrapeJob.seen_at.is_(None), ScrapeItem.first_seen > ScrapeJob.seen_at),
                )
                .group_by(ScrapeItem.job_id)
            )
        ).all()
    )
    return {j.id: (int(total.get(j.id, 0)), int(unseen.get(j.id, 0))) for j in jobs}


# --- ophalen ------------------------------------------------------------------------------------


@dataclass
class Crawl:
    items: dict[str, tuple[dict[str, Any], str]] = field(default_factory=dict)
    pages: int = 0
    errors: list[str] = field(default_factory=list)
    full: bool = False  # MAX_ITEMS_RUN bereikt


@dataclass
class Cfg:
    """Wat een run van de opdracht nodig heeft, los van de databank."""

    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    urls: list[str]
    method: str
    body: str
    headers: dict[str, str]
    max_pages: int
    delay_ms: int
    spec: sx.Spec
    detail_field: str
    detail_fields: list[sx.Field]
    notify: str
    webhook: str
    keep: int
    last_ok_at: datetime | None
    sitemap: sm.Sitemap | None = None
    keys: list[str] = field(default_factory=list)


def cfg_of(job: ScrapeJob, settings: Settings) -> Cfg:
    sitemap = sm.clean(job.fields) if job.source == "sitemap" else None
    return Cfg(
        id=job.id,
        user_id=job.user_id,
        name=job.name,
        urls=list(job.urls or []),
        method=job.method,
        body=job.body or "",
        headers=headers_of(settings, job),
        max_pages=job.max_pages,
        delay_ms=job.delay_ms,
        spec=spec_of(job),
        detail_field=job.detail_field,
        detail_fields=detail_spec(job),
        notify=job.notify,
        webhook=job.webhook,
        keep=job.keep,
        last_ok_at=aware(job.last_ok_at),
        sitemap=sitemap,
        keys=sm.key_columns(sitemap) if sitemap is not None else [],
    )


def internet_only() -> bool:
    from app import plugins

    return bool(plugins.options_of(plugins.current(), PLUGIN).get("alleen_internet"))


async def fetch(cfg: Cfg, url: str, only: bool, page: int = 1) -> ws.Fetched:
    """Eén pagina van de opdracht: GET, of POST met de inhoud ({page} ingevuld)."""
    content = None
    if cfg.method == "POST" and cfg.body:
        content = cfg.body.replace("{page}", str(page))
    return await ws.fetch_page(url, only, method=cfg.method, content=content, headers=cfg.headers)


async def crawl_sitemap(cfg: Cfg, only: bool) -> Crawl:
    """Een sitemap zoals WebScraper.io (scraper_sitemap.py): de start-adressen (met hun reeksen),
    links met kinderen volgen, paginering, elke pagina één keer, hoogstens max_pages."""
    assert cfg.sitemap is not None
    out = Crawl()

    async def get(url: str) -> tuple[str, str]:
        page = await ws.fetch_page(url, only, headers=cfg.headers)
        return page.text, page.url

    result = await sm.crawl(
        cfg.sitemap,
        sm.start_urls(cfg.urls),
        get,
        max_pages=cfg.max_pages,
        delay_ms=cfg.delay_ms,
        max_records=MAX_ITEMS_RUN,
    )
    out.pages, out.errors, out.full = result.pages, result.errors, result.full
    for data, url in result.records:
        key = sm.item_key(data, cfg.keys)
        if key not in out.items:
            out.items[key] = (data, url)
    return out


async def crawl(cfg: Cfg, only: bool) -> Crawl:
    """Alle pagina's van de opdracht ophalen (met de wachttijd ertussen) en de items verzamelen,
    zonder dubbels (op sleutel)."""
    if cfg.sitemap is not None:
        return await crawl_sitemap(cfg, only)
    out = Crawl()
    first = True
    for start in cfg.urls:
        paged = "{page}" in start or (cfg.method == "POST" and "{page}" in cfg.body)
        number = 1
        url = sx.page_url(start, number)
        visited: set[tuple[str, int]] = set()
        for _ in range(cfg.max_pages):
            if (url, number if paged else 0) in visited:
                break
            visited.add((url, number if paged else 0))
            if not first and cfg.delay_ms:
                await asyncio.sleep(cfg.delay_ms / 1000)
            first = False
            try:
                page = await fetch(cfg, url, only, number)
                ex = await asyncio.to_thread(sx.extract, page.text, page.url, cfg.spec)
            except ws.WatchError as e:
                out.errors.append(e.code)
                break
            except sx.SpecError as e:
                out.errors.append(e.code)
                break
            out.pages += 1
            added = 0
            for data in ex.items:
                key = sx.item_key(data, cfg.spec.fields)
                if key not in out.items:
                    out.items[key] = (data, page.url)
                    added += 1
            if len(out.items) >= MAX_ITEMS_RUN:
                out.full = True
                return out
            if paged:
                if added == 0:
                    break
                number += 1
                url = sx.page_url(start, number)
            elif ex.next_url:
                url = ex.next_url
            else:
                break
    return out


# --- een run ------------------------------------------------------------------------------------


async def begin(
    session: AsyncSession, job: ScrapeJob, *, manual: bool, scheduled: bool = False
) -> ScrapeRun | None:
    """Het slot nemen en een run beginnen; None als hij al loopt (of een andere node de beurt
    nam)."""
    at = now()
    values: dict[str, Any] = {"running_at": at}
    if job.interval_min:
        values["next_run_at"] = at + timedelta(minutes=job.interval_min)
    where = [
        ScrapeJob.id == job.id,
        or_(ScrapeJob.running_at.is_(None), ScrapeJob.running_at < at - STALE),
    ]
    if scheduled:
        where.append(ScrapeJob.next_run_at == job.next_run_at)
    r = await session.execute(
        update(ScrapeJob)
        .where(*where)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    await session.commit()
    if r.rowcount != 1:
        return None
    await session.refresh(job)
    run = ScrapeRun(job_id=job.id, started_at=at, manual=manual, status="running")
    session.add(run)
    await session.commit()
    events.publish([job.user_id], "webscraper", {"id": str(job.id), "state": "running"})
    return run


@dataclass
class Outcome:
    status: str
    error: str | None = None
    pages: int = 0
    found: int = 0
    new: list[uuid.UUID] = field(default_factory=list)
    changed: list[uuid.UUID] = field(default_factory=list)
    gone: int = 0
    first: bool = False  # de eerste keer dat er items zijn: geen melding voor alles


async def _store(maker: async_sessionmaker, cfg: Cfg, result: Crawl, at: datetime) -> Outcome:
    """De gevonden items bewaren: nieuw, gewijzigd (de vorige data in prev) of nog altijd daar."""
    if result.pages == 0:
        return Outcome("failed", result.errors[0] if result.errors else "unreachable")
    status = "partial" if result.errors else "ok"
    error = result.errors[0] if result.errors else ("full" if result.full else None)
    if not result.items and status == "ok":
        status, error = "empty", "empty"
    out = Outcome(status, error, result.pages, len(result.items))
    async with maker() as session:
        existing = {
            it.key: it
            for it in (
                await session.scalars(select(ScrapeItem).where(ScrapeItem.job_id == cfg.id))
            ).all()
        }
        out.first = not existing
        for pos, (key, (data, url)) in enumerate(result.items.items()):
            it = existing.get(key)
            if it is None:
                it = ScrapeItem(
                    id=uuid.uuid4(),
                    job_id=cfg.id,
                    key=key,
                    pos=pos,
                    url=url[:2000],
                    data=data,
                    first_seen=at,
                    last_seen=at,
                )
                session.add(it)
                out.new.append(it.id)
                continue
            it.last_seen, it.url, it.pos = at, url[:2000], pos
            if it.data != data:
                it.prev, it.data, it.changed_at, it.detail_at = it.data, data, at, None
                out.changed.append(it.id)
        if status == "ok":
            prev_ok = cfg.last_ok_at
            out.gone = sum(
                1
                for key, it in existing.items()
                if key not in result.items
                and (prev_ok is None or (aware(it.last_seen) or at) >= prev_ok)
            )
        await session.commit()
        await _trim_items(session, cfg)
    return out


async def _trim_items(session: AsyncSession, cfg: Cfg) -> None:
    total = int(
        await session.scalar(
            select(func.count()).select_from(ScrapeItem).where(ScrapeItem.job_id == cfg.id)
        )
        or 0
    )
    if total <= cfg.keep:
        return
    old = (
        await session.scalars(
            select(ScrapeItem.id)
            .where(ScrapeItem.job_id == cfg.id)
            .order_by(ScrapeItem.last_seen, ScrapeItem.first_seen)
            .limit(total - cfg.keep)
        )
    ).all()
    await session.execute(delete(ScrapeItem).where(ScrapeItem.id.in_(old)))
    await session.commit()


async def _details(maker: async_sessionmaker, cfg: Cfg, only: bool) -> int:
    """De detailpagina's van items zonder details (nieuw of gewijzigd), hoogstens MAX_DETAIL;
    het aantal dat mislukte. Een pagina die niet bestaat (4xx) krijgt een lege detail en wordt
    niet opnieuw geprobeerd; onbereikbaar wel, de volgende run."""
    if not cfg.detail_field or not cfg.detail_fields:
        return 0
    async with maker() as session:
        rows = (
            await session.execute(
                select(ScrapeItem.id, ScrapeItem.data)
                .where(ScrapeItem.job_id == cfg.id, ScrapeItem.detail_at.is_(None))
                .order_by(ScrapeItem.first_seen.desc())
                .limit(MAX_DETAIL)
            )
        ).all()
    failed = 0
    results: dict[uuid.UUID, dict[str, Any]] = {}
    for i, (item_id, data) in enumerate(rows):
        link = (data or {}).get(cfg.detail_field)
        link = link[0] if isinstance(link, list) and link else link
        if not isinstance(link, str) or not ws.URL.match(link):
            results[item_id] = {}
            continue
        if i and cfg.delay_ms:
            await asyncio.sleep(cfg.delay_ms / 1000)
        try:
            page = await ws.fetch_page(link, only, headers=cfg.headers)
            results[item_id] = await asyncio.to_thread(
                sx.detail, page.text, page.url, cfg.spec.source, cfg.detail_fields
            )
        except ws.WatchError as e:
            failed += 1
            if e.code.startswith("status_4") or e.code in ("kind", "too_big", "private"):
                results[item_id] = {}
        except sx.SpecError:
            failed += 1
            results[item_id] = {}
    if results:
        at = now()
        async with maker() as session:
            for item_id, detail in results.items():
                it = await session.get(ScrapeItem, item_id)
                if it is not None:
                    it.detail, it.detail_at = detail, at
            await session.commit()
    return failed


def flat(it: ScrapeItem) -> dict[str, Any]:
    """De velden van een item (lijstpagina en detailpagina) in één object."""
    return {**(it.detail or {}), **(it.data or {})} if it.detail else dict(it.data or {})


async def _webhook(cfg: Cfg, payload: dict[str, Any], only: bool) -> str | None:
    """De nieuwe en gewijzigde items naar het webhook-adres (POST, JSON); een foutcode of None."""

    async def guard(request: httpx.Request) -> None:
        if only and await asyncio.to_thread(ws._private, request.url.host):
            raise ws.WatchError("private")

    try:
        async with httpx.AsyncClient(
            timeout=WEBHOOK_TIMEOUT,
            follow_redirects=False,
            headers={"User-Agent": "platform-webscraper"},
            event_hooks={"request": [guard]},
        ) as client:
            r = await client.post(cfg.webhook, json=payload)
    except ws.WatchError as e:
        return f"webhook_{e.code}"
    except httpx.HTTPError:
        return "webhook_unreachable"
    return f"webhook_status_{r.status_code}" if r.status_code >= 400 else None


async def execute(
    maker: async_sessionmaker, settings: Settings, job_id: uuid.UUID, run_id: uuid.UUID
) -> None:
    """De run zelf (na begin): ophalen, bewaren, details, melding, webhook. Geeft het slot altijd
    terug, ook na een fout."""
    user_id: uuid.UUID | None = None
    outcome = Outcome("failed", "internal")
    beat = asyncio.create_task(_heartbeat(maker, job_id))
    try:
        async with maker() as session:
            job = await session.get(ScrapeJob, job_id)
            run = await session.get(ScrapeRun, run_id)
            if job is None or run is None:
                return
            user_id = job.user_id
            cfg = cfg_of(job, settings)
            at = aware(run.started_at) or now()
        only = internet_only()
        result = await crawl(cfg, only)
        outcome = await _store(maker, cfg, result, at)
        if outcome.status in ("ok", "partial", "empty"):
            failed = await _details(maker, cfg, only)
            if failed and outcome.error is None:
                outcome.error = "detail"
        await _announce(maker, cfg, outcome, only)
    except asyncio.CancelledError:
        outcome = Outcome("failed", "stopped")
        raise
    except Exception:  # noqa: BLE001 - een rare pagina breekt de taak niet
        log.exception("webscraper: run van %s mislukt", job_id)
        outcome = Outcome("failed", "internal")
    finally:
        beat.cancel()
        await _finish(maker, job_id, run_id, outcome)
        if user_id is not None:
            events.publish([user_id], "webscraper", {"id": str(job_id), "state": "done"})


async def _heartbeat(maker: async_sessionmaker, job_id: uuid.UUID) -> None:
    """Het slot vers houden zolang de run loopt: een run van 1000 pagina's met een wachttijd duurt
    langer dan STALE, en dan mag geen andere node (of de knop) hem nog eens beginnen."""
    while True:
        await asyncio.sleep(HEARTBEAT)
        try:
            async with maker() as session:
                await session.execute(
                    update(ScrapeJob)
                    .where(ScrapeJob.id == job_id, ScrapeJob.running_at.is_not(None))
                    .values(running_at=now())
                    .execution_options(synchronize_session=False)
                )
                await session.commit()
        except Exception:  # noqa: BLE001 - de volgende keer opnieuw
            log.warning("webscraper: slot van %s niet ververst", job_id, exc_info=True)


async def _announce(maker: async_sessionmaker, cfg: Cfg, outcome: Outcome, only: bool) -> None:
    """Een melding (niet bij de eerste run: dan is alles nieuw) en de webhook (ook de eerste
    keer: een ander systeem wil alles)."""
    news = bool(outcome.new) or (cfg.notify == "all" and bool(outcome.changed))
    tell = news and cfg.notify != "none" and not outcome.first
    hook = bool(cfg.webhook) and bool(outcome.new or outcome.changed)
    if not tell and not hook:
        return
    async with maker() as session:
        if tell:
            await notify.add(
                session,
                [cfg.user_id],
                "scrape",
                {
                    "name": cfg.name,
                    "new": len(outcome.new),
                    "changed": len(outcome.changed) if cfg.notify == "all" else 0,
                },
                link=f"/webscraper/{cfg.id}",
            )
        if not hook:
            return
        ids = [*outcome.new, *outcome.changed][:WEBHOOK_ITEMS]
        rows = {
            it.id: it
            for it in (
                await session.scalars(select(ScrapeItem).where(ScrapeItem.id.in_(ids)))
            ).all()
        }
    new = [item_export(rows[i]) for i in outcome.new if i in rows]
    upd = [item_export(rows[i]) for i in outcome.changed if i in rows]
    payload = {
        "job": {"id": str(cfg.id), "name": cfg.name},
        "new": new,
        "changed": upd,
    }
    error = await _webhook(cfg, payload, only)
    if error and outcome.error is None:
        outcome.error = error


async def _finish(
    maker: async_sessionmaker, job_id: uuid.UUID, run_id: uuid.UUID, outcome: Outcome
) -> None:
    at = now()
    async with maker() as session:
        run = await session.get(ScrapeRun, run_id)
        job = await session.get(ScrapeJob, job_id)
        if run is not None:
            run.finished_at, run.status, run.error = at, outcome.status, outcome.error
            run.pages, run.found, run.gone = outcome.pages, outcome.found, outcome.gone
            run.new, run.changed = len(outcome.new), len(outcome.changed)
        if job is not None:
            job.running_at = None
            job.last_run_at = run.started_at if run is not None else at
            job.last_status, job.last_error = outcome.status, outcome.error
            job.last_new = len(outcome.new)
            if outcome.status == "ok" and run is not None:
                job.last_ok_at = run.started_at
        await session.commit()
        cutoff = await session.scalar(
            select(ScrapeRun.started_at)
            .where(ScrapeRun.job_id == job_id)
            .order_by(ScrapeRun.started_at.desc())
            .offset(KEEP_RUNS)
            .limit(1)
        )
        if cutoff is not None:
            await session.execute(
                delete(ScrapeRun).where(ScrapeRun.job_id == job_id, ScrapeRun.started_at <= cutoff)
            )
            await session.commit()


def maker_of(settings: Settings) -> async_sessionmaker:
    return async_sessionmaker(get_engine(settings), expire_on_commit=False)


def spawn(work: Coroutine[Any, Any, None]) -> None:
    """Een run op de achtergrond (de knop "Nu ophalen"); de taak blijft bewaard tot ze klaar is."""
    task = asyncio.create_task(work)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# --- de taak ------------------------------------------------------------------------------------


async def due(session: AsyncSession) -> list[uuid.UUID]:
    rows = await session.scalars(
        select(ScrapeJob.id)
        .where(
            ScrapeJob.paused.is_(False),
            ScrapeJob.interval_min.is_not(None),
            ScrapeJob.next_run_at <= now(),
        )
        .order_by(ScrapeJob.next_run_at)
        .limit(PER_ROUND)
    )
    return list(rows.all())


async def run_round(settings: Settings) -> int:
    """Eén ronde: de opdrachten die aan de beurt zijn. Het aantal runs."""
    maker = maker_of(settings)
    async with maker() as session:
        ids = await due(session)
    if not ids:
        return 0
    gate = asyncio.Semaphore(PARALLEL)
    done = 0

    async def one(job_id: uuid.UUID) -> None:
        nonlocal done
        async with gate:
            async with maker() as session:
                job = await session.get(ScrapeJob, job_id)
                if job is None or job.paused:
                    return
                run = await begin(session, job, manual=False, scheduled=True)
            if run is None:
                return
            await execute(maker, settings, job_id, run.id)
            done += 1

    await asyncio.gather(*(one(i) for i in ids))
    return done


async def loop(settings: Settings) -> None:
    """De taak van de plugin."""
    await asyncio.sleep(10)
    while True:
        try:
            await run_round(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - de volgende ronde opnieuw
            log.exception("webscraper: ronde mislukt")
        await asyncio.sleep(ROUND_S)


# --- resultaten ---------------------------------------------------------------------------------


def item_public(
    it: ScrapeItem, since: datetime | None = None, ok_at: datetime | None = None
) -> dict[str, Any]:
    first = aware(it.first_seen)
    return {
        "id": str(it.id),
        "data": it.data or {},
        "detail": it.detail or {},
        "prev": it.prev if it.changed_at else None,
        "url": it.url,
        "first_seen": iso(it.first_seen),
        "last_seen": iso(it.last_seen),
        "changed_at": iso(it.changed_at),
        "new": bool(since is None or (first and first > since)),
        "gone": bool(ok_at and (aware(it.last_seen) or ok_at) < ok_at),
    }


def item_export(it: ScrapeItem, ok_at: datetime | None = None) -> dict[str, Any]:
    """Een item als plat object (export JSON, webhook): de velden en, met _ vooraan, wanneer het
    gevonden werd, wanneer het laatst gezien, of het verdwenen is en op welke pagina."""
    return {
        **flat(it),
        "_found": iso(it.first_seen),
        "_last_seen": iso(it.last_seen),
        "_changed": iso(it.changed_at),
        "_gone": bool(ok_at and (aware(it.last_seen) or ok_at) < ok_at),
        "_page": it.url,
    }


def columns(job: ScrapeJob) -> list[str]:
    if job.source == "sitemap":
        return sm.columns(job.fields)
    names = [f["name"] for f in job.fields or []]
    return names + [f["name"] for f in job.detail_fields or [] if f["name"] not in names]


def column_attrs(job: ScrapeJob) -> dict[str, str]:
    """Wat er in elke kolom staat: text, html, href, src (of een attribuut): voor links in de
    resultaten en de feed."""
    if job.source == "sitemap":
        return {
            c: "href" if c.endswith("-href") else "src" if c.endswith("-src") else "text"
            for c in columns(job)
        }
    return {
        f["name"]: f.get("attr", "text") for f in [*(job.fields or []), *(job.detail_fields or [])]
    }


def cell(value: Any) -> str:
    if isinstance(value, list):
        return " | ".join(str(v) for v in value)
    return "" if value is None else str(value)
