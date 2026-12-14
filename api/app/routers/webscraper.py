"""Webscraper (plugin webscraper, app/scraper.py, app/scraper_extract.py, app/scraper_sitemap.py,
docs/webscraper.md).

Voor de ingelogde gebruiker (niet voor een gast), elk zijn eigen opdrachten:

    GET    /api/v1/webscraper/jobs                    → {items: [opdracht]}
    POST   /api/v1/webscraper/jobs                    {name, urls, item, fields, ...} → opdracht
    GET    /api/v1/webscraper/jobs/{id}               → opdracht (met de kopteksten)
    PATCH  /api/v1/webscraper/jobs/{id}               → opdracht
    DELETE /api/v1/webscraper/jobs/{id}               → 204 (met alle resultaten)
    POST   /api/v1/webscraper/jobs/{id}/copy          → de kopie
    POST   /api/v1/webscraper/jobs/{id}/run?wait=     → 202 run (op de achtergrond); met wait=true
                                                         wacht hij en geeft hij de run terug
    POST   /api/v1/webscraper/jobs/{id}/seen          → 204 (de nieuwe items gezien)
    GET    /api/v1/webscraper/jobs/{id}/items         ?state=all|current|new|changed|gone
                                                      &since=&q=&offset=&limit=
                                                      → {items, total, columns}
    DELETE /api/v1/webscraper/jobs/{id}/items         → 204 (resultaten wissen)
    GET    /api/v1/webscraper/jobs/{id}/runs          → {items} (nieuwste eerst)
    GET    /api/v1/webscraper/jobs/{id}/export.csv    → CSV (puntkomma, voor Excel)
    GET    /api/v1/webscraper/jobs/{id}/export.json   → JSON
    GET    /api/v1/webscraper/jobs/{id}/export.xlsx   → Excel
    GET    /api/v1/webscraper/jobs/{id}/feed          → {key} of {key: null}
    POST   /api/v1/webscraper/jobs/{id}/feed          → {key}: een nieuwe sleutel
    DELETE /api/v1/webscraper/jobs/{id}/feed          → 204: geen feed meer
    POST   /api/v1/webscraper/preview                 {url, source, item, fields, ...}
                                                      → {items, count, next_url, suggestions}
    POST   /api/v1/webscraper/instant                 {url, html?, pick?} → de lijsten en tabellen
                                                      op de pagina, de kolommen en rijen van de
                                                      gekozen, de volgende pagina; met {item,
                                                      columns, next} haalt hij een volgende
                                                      pagina op dezelfde manier (snel scrapen)
    POST   /api/v1/webscraper/xlsx                    {name, columns, rows} → Excel
    POST   /api/v1/webscraper/sitemap/preview         {url, selectors, parent?} → wat een sitemap
                                                      (zoals WebScraper.io) op die pagina vindt:
                                                      records, aantallen per selector, links
    POST   /api/v1/webscraper/sitemap/convert         {name, urls, item, fields, next, ...}
                                                      → de opdracht als WebScraper.io-sitemap
    GET    /api/v1/webscraper/jobs/{id}/sitemap.json  → de opdracht als WebScraper.io-sitemap
    GET    /api/v1/webscraper/definitions             → de opzet van alle opdrachten (een bestand)
    POST   /api/v1/webscraper/definitions             {jobs: [...]} → {added, errors}; een
                                                      sitemap van WebScraper.io mag ook

Zonder inloggen, met de sleutel (een verkeerde sleutel geeft 404, zoals een opdracht die niet
bestaat; ?key= maskeert de toegangslog):

    GET    /api/v1/webscraper/feed/{id}.xml?key=      → RSS 2.0
    GET    /api/v1/webscraper/feed/{id}.json?key=     → JSON Feed 1.1
"""

from __future__ import annotations

import asyncio
import csv
import hmac
import io
import json
import re
import secrets
import uuid
from datetime import UTC, datetime
from email.utils import format_datetime
from html import escape as html_escape
from typing import Annotated, Any, Literal
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, false, func, select

from app import scraper as sc
from app import scraper_extract as sx
from app import scraper_instant as si
from app import scraper_sitemap as sm
from app import scraper_xlsx as xl
from app import websites as ws
from app import websites_text as wt
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import ScrapeItem, ScrapeJob, ScrapeRun
from app.security import CurrentUser
from app.text import fold

router = APIRouter(prefix="/api/v1/webscraper", tags=["webscraper"])
Cfg = Annotated[Settings, Depends(get_settings)]
FEED_ITEMS = 50

_ERRORS: dict[str, dict[str, Any]] = {
    "not_found": {"status": 404, "code": "not_found", "message": "Niet gevonden"},
    "too_many": {
        "status": 409,
        "code": "webscraper_too_many",
        "message": "Je hebt al het maximum aantal opdrachten",
    },
    "running": {
        "status": 409,
        "code": "webscraper_running",
        "message": "Deze opdracht is al bezig",
    },
    "name": {"status": 422, "code": "webscraper_name", "message": "Geef de opdracht een naam"},
    "url": {
        "status": 422,
        "code": "webscraper_url",
        "message": "Dit adres klopt niet (het begint met http:// of https://): {about}",
    },
    "urls": {
        "status": 422,
        "code": "webscraper_urls",
        "message": "Geef één tot twintig adressen (een sitemap: tot 500)",
    },
    "source": {
        "status": 422,
        "code": "webscraper_source",
        "message": "Kies HTML, JSON of een sitemap",
    },
    "method": {"status": 422, "code": "webscraper_method", "message": "Kies GET of POST"},
    "headers": {
        "status": 422,
        "code": "webscraper_headers",
        "message": "Deze koptekst kan niet: {about}",
    },
    "notify": {
        "status": 422,
        "code": "webscraper_notify",
        "message": "Kies wanneer je een melding wilt",
    },
    "webhook": {
        "status": 422,
        "code": "webscraper_webhook",
        "message": "Het webhook-adres klopt niet (het begint met http:// of https://)",
    },
    "detail_field": {
        "status": 422,
        "code": "webscraper_detail_field",
        "message": "Het veld met de link naar de detailpagina bestaat niet: {about}",
    },
    "selector": {
        "status": 422,
        "code": "webscraper_selector",
        "message": "Deze selector begrijpen we niet ({about}): een CSS-selector of een "
        "eenvoudige XPath",
    },
    "path": {
        "status": 422,
        "code": "webscraper_path",
        "message": "Dit JSON-pad klopt niet ({about}): sleutels met punten, zoals data.items",
    },
    "regex": {
        "status": 422,
        "code": "webscraper_regex",
        "message": "Deze regex klopt niet ({about})",
    },
    "regex_slow": {
        "status": 422,
        "code": "webscraper_regex_slow",
        "message": "Deze regex kan heel traag worden ({about}): geen herhaling binnen een "
        "herhaling zoals (a+)+",
    },
    "field_name": {
        "status": 422,
        "code": "webscraper_field_name",
        "message": "Elk veld heeft een eigen naam nodig, zonder _ vooraan ({about})",
    },
    "field_attr": {
        "status": 422,
        "code": "webscraper_field_attr",
        "message": "Dit attribuut kan niet ({about})",
    },
    "fields": {
        "status": 422,
        "code": "webscraper_fields",
        "message": "De velden kloppen niet (hoogstens 30)",
    },
    "no_fields": {
        "status": 422,
        "code": "webscraper_no_fields",
        "message": "Geef minstens één veld",
    },
    "not_json": {"status": 422, "code": "webscraper_not_json", "message": "De pagina is geen JSON"},
    "sitemap": {
        "status": 422,
        "code": "webscraper_sitemap",
        "message": "Dit is geen sitemap van WebScraper.io (met startUrl en selectors)",
    },
    "selectors": {
        "status": 422,
        "code": "webscraper_selectors",
        "message": "Een sitemap heeft één tot honderd selectors",
    },
    "selector_id": {
        "status": 422,
        "code": "webscraper_selector_id",
        "message": "Elke selector en kolom heeft een eigen naam nodig, zonder _ vooraan ({about})",
    },
    "selector_type": {
        "status": 422,
        "code": "webscraper_selector_type",
        "message": "Deze soort selector kennen we niet ({about})",
    },
    "selector_parent": {
        "status": 422,
        "code": "webscraper_selector_parent",
        "message": "De ouder van deze selector bestaat niet of kan geen kinderen hebben ({about})",
    },
    "selector_cycle": {
        "status": 422,
        "code": "webscraper_selector_cycle",
        "message": "Deze element-selector staat (via andere) onder zichzelf ({about})",
    },
    "table": {
        "status": 422,
        "code": "webscraper_table",
        "message": "De kolommen van deze tabel-selector kloppen niet ({about})",
    },
    "not_html": {
        "status": 409,
        "code": "webscraper_not_html",
        "message": "Een JSON-opdracht kan geen sitemap worden: WebScraper.io werkt met webpagina's",
    },
}
_ABOUT = {"item": "items", "next": "volgende pagina"}


def _fail(e: sc.ScrapeError | sx.SpecError):
    entry = _ERRORS.get(e.code) or _ERRORS["fields"]
    about = _ABOUT.get(e.about, e.about)
    message = entry["message"].format(about=about)
    if "{about}" in entry["message"]:
        return fail(entry["status"], entry["code"], message, about=about)
    return fail(entry["status"], entry["code"], message)


async def _user(user: CurrentUser):
    if user.role == "guest":
        raise fail(403, "guest", "Niet voor gasten")
    return user


Me = Annotated[Any, Depends(_user)]
Headers = list[dict[str, str]] | dict[str, str] | str | None


class JobIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    urls: list[str] | str
    source: Literal["html", "json", "sitemap"] = "html"
    method: Literal["GET", "POST"] = "GET"
    body: str = Field("", max_length=sc.MAX_BODY)
    headers: Headers = None
    item: str = Field("", max_length=sx.MAX_SELECTOR)
    # Bij een sitemap: de selectors van WebScraper.io
    fields: list[dict[str, Any]] = Field(default_factory=list, max_length=sm.MAX_SELECTORS)
    next: str = Field("", max_length=sx.MAX_SELECTOR)
    # Hoogstens 50 per adres; een sitemap tot 1000 per run
    max_pages: int = Field(1, ge=1, le=sm.MAX_PAGES)
    detail_field: str = Field("", max_length=60)
    detail_fields: list[dict[str, Any]] = Field(default_factory=list, max_length=sx.MAX_FIELDS)
    delay_ms: int = Field(1000, ge=0, le=sc.MAX_DELAY_MS)
    interval_min: int | None = Field(None, ge=0, le=sc.MAX_INTERVAL)
    notify: Literal["none", "new", "all"] = "new"
    webhook: str = Field("", max_length=2000)
    keep: int = Field(sc.DEFAULT_KEEP, ge=sc.MIN_KEEP, le=sc.MAX_KEEP)
    paused: bool = False


class JobPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    urls: list[str] | str | None = None
    source: Literal["html", "json", "sitemap"] | None = None
    method: Literal["GET", "POST"] | None = None
    body: str | None = Field(None, max_length=sc.MAX_BODY)
    headers: Headers = None
    item: str | None = Field(None, max_length=sx.MAX_SELECTOR)
    fields: list[dict[str, Any]] | None = Field(None, max_length=sm.MAX_SELECTORS)
    next: str | None = Field(None, max_length=sx.MAX_SELECTOR)
    max_pages: int | None = Field(None, ge=1, le=sm.MAX_PAGES)
    detail_field: str | None = Field(None, max_length=60)
    detail_fields: list[dict[str, Any]] | None = Field(None, max_length=sx.MAX_FIELDS)
    delay_ms: int | None = Field(None, ge=0, le=sc.MAX_DELAY_MS)
    interval_min: int | None = Field(None, ge=0, le=sc.MAX_INTERVAL)
    notify: Literal["none", "new", "all"] | None = None
    webhook: str | None = Field(None, max_length=2000)
    keep: int | None = Field(None, ge=sc.MIN_KEEP, le=sc.MAX_KEEP)
    paused: bool | None = None


class PreviewIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    source: Literal["html", "json"] = "html"
    method: Literal["GET", "POST"] = "GET"
    body: str = Field("", max_length=sc.MAX_BODY)
    headers: Headers = None
    item: str = Field("", max_length=sx.MAX_SELECTOR)
    fields: list[dict[str, Any]] = Field(default_factory=list, max_length=sx.MAX_FIELDS)
    next: str = Field("", max_length=sx.MAX_SELECTOR)
    detail_field: str = Field("", max_length=60)
    detail_fields: list[dict[str, Any]] = Field(default_factory=list, max_length=sx.MAX_FIELDS)
    suggest: bool = True


class InstantIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    # De HTML van de pagina zoals je browser hem toont (de bladwijzer): dan haalt de server
    # niets op, ook geen pagina die pas met JavaScript zijn inhoud krijgt
    html: str | None = Field(None, max_length=si.MAX_HTML)
    headers: Headers = None
    item: str = Field("", max_length=sx.MAX_SELECTOR)
    columns: list[dict[str, Any]] = Field(default_factory=list, max_length=sx.MAX_FIELDS)
    next: str = Field("", max_length=sx.MAX_SELECTOR)
    pick: int = Field(0, ge=0, le=si.MAX_TABLES - 1)


class XlsxIn(BaseModel):
    name: str = Field("webscraper", max_length=200)
    columns: list[str] = Field(max_length=200)
    rows: list[list[Any]] = Field(max_length=xl.MAX_ROWS)


class DefinitionsIn(BaseModel):
    # Opdrachten van GET /definitions, of sitemaps van WebScraper.io
    jobs: list[dict[str, Any]] = Field(max_length=sc.MAX_JOBS)


class SitemapPreviewIn(BaseModel):
    url: str = Field(min_length=8, max_length=2000)
    selectors: list[dict[str, Any]] = Field(max_length=sm.MAX_SELECTORS)
    # Welke selector deze pagina opende (_root: een start-adres)
    parent: str = Field(sm.ROOT, max_length=200)
    headers: Headers = None


class ConvertIn(BaseModel):
    name: str = Field("webscraper", max_length=200)
    urls: list[str] = Field(default_factory=list, max_length=sc.MAX_URLS)
    source: Literal["html", "json", "sitemap"] = "html"
    item: str = Field("", max_length=sx.MAX_SELECTOR)
    fields: list[dict[str, Any]] = Field(default_factory=list, max_length=sm.MAX_SELECTORS)
    next: str = Field("", max_length=sx.MAX_SELECTOR)
    max_pages: int = Field(1, ge=1, le=sm.MAX_PAGES)
    detail_field: str = Field("", max_length=60)
    detail_fields: list[dict[str, Any]] = Field(default_factory=list, max_length=sx.MAX_FIELDS)


async def _own(session, user, job_id: uuid.UUID) -> ScrapeJob:
    try:
        return await sc.own(session, user.id, job_id)
    except sc.ScrapeError as e:
        raise _fail(e) from None


async def _one(session, job: ScrapeJob, settings: Settings | None = None) -> dict[str, Any]:
    n, unseen = (await sc.counts(session, [job]))[job.id]
    return sc.public(job, n, unseen, settings)


def _run_public(run: ScrapeRun) -> dict[str, Any]:
    return {
        "id": str(run.id),
        "started_at": sc.iso(run.started_at),
        "finished_at": sc.iso(run.finished_at),
        "status": run.status,
        "manual": run.manual,
        "pages": run.pages,
        "found": run.found,
        "new": run.new,
        "changed": run.changed,
        "gone": run.gone,
        "error": run.error,
    }


# --- opdrachten ---------------------------------------------------------------------------------


@router.get("/jobs")
async def list_jobs(user: Me, session: Session) -> dict[str, Any]:
    jobs = list(
        (await session.scalars(select(ScrapeJob).where(ScrapeJob.user_id == user.id))).all()
    )
    jobs.sort(key=lambda j: (j.name.casefold(), j.created_at))
    numbers = await sc.counts(session, jobs)
    return {"items": [sc.public(j, *numbers[j.id]) for j in jobs]}


def _job_data(body: JobIn) -> dict[str, Any]:
    data = body.model_dump()
    if body.source == "sitemap" and "max_pages" not in body.model_fields_set:
        data["max_pages"] = sm.DEFAULT_PAGES  # een sitemap gaat meer pagina's af
    return data


@router.post("/jobs", status_code=201)
async def add(body: JobIn, user: Me, session: Session, settings: Cfg) -> dict[str, Any]:
    try:
        job = await sc.create(session, settings, user.id, _job_data(body))
    except (sc.ScrapeError, sx.SpecError) as e:
        raise _fail(e) from None
    return await _one(session, job, settings)


@router.get("/jobs/{job_id}")
async def get_job(job_id: uuid.UUID, user: Me, session: Session, settings: Cfg) -> dict:
    return await _one(session, await _own(session, user, job_id), settings)


@router.patch("/jobs/{job_id}")
async def edit(
    job_id: uuid.UUID, body: JobPatch, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    job = await _own(session, user, job_id)
    data = body.model_dump(exclude_unset=True)
    try:
        sc.apply(job, data, settings)
    except (sc.ScrapeError, sx.SpecError) as e:
        await session.rollback()
        raise _fail(e) from None
    await session.commit()
    return await _one(session, job, settings)


@router.delete("/jobs/{job_id}", status_code=204)
async def remove(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    await session.delete(job)
    await session.commit()
    return Response(status_code=204)


@router.post("/jobs/{job_id}/copy", status_code=201)
async def copy(job_id: uuid.UUID, user: Me, session: Session, settings: Cfg) -> dict:
    job = await _own(session, user, job_id)
    data = sc.definition(job)
    data["name"] = f"{job.name} (kopie)"[:200]
    data["headers"] = sc.headers_of(settings, job)
    data["paused"] = True
    try:
        twin = await sc.create(session, settings, user.id, data)
    except (sc.ScrapeError, sx.SpecError) as e:
        raise _fail(e) from None
    return await _one(session, twin, settings)


@router.post("/jobs/{job_id}/run", status_code=202)
async def run_now(
    job_id: uuid.UUID,
    user: Me,
    session: Session,
    settings: Cfg,
    response: Response,
    wait: bool = False,
) -> dict[str, Any]:
    job = await _own(session, user, job_id)
    run = await sc.begin(session, job, manual=True)
    if run is None:
        raise _fail(sc.ScrapeError("running"))
    maker = sc.maker_of(settings)
    if not wait:
        sc.spawn(sc.execute(maker, settings, job.id, run.id))
        return _run_public(run)
    await sc.execute(maker, settings, job.id, run.id)
    await session.refresh(run)
    response.status_code = 200
    return _run_public(run)


@router.post("/jobs/{job_id}/seen", status_code=204)
async def seen(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    job.seen_at = sc.now()
    await session.commit()
    return Response(status_code=204)


def _haystack(it: ScrapeItem) -> str:
    values = [sc.cell(v) for v in sc.flat(it).values()]
    return fold(" ".join(values))


@router.get("/jobs/{job_id}/items")
async def items(
    job_id: uuid.UUID,
    user: Me,
    session: Session,
    state: Literal["all", "current", "new", "changed", "gone"] = "all",
    since: datetime | None = None,
    q: Annotated[str, Query(max_length=200)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    job = await _own(session, user, job_id)
    ok_at = sc.aware(job.last_ok_at)
    since = since.astimezone(UTC) if since and since.tzinfo else sc.aware(since)
    stmt = select(ScrapeItem).where(ScrapeItem.job_id == job.id)
    if state == "new" and since is not None:
        stmt = stmt.where(ScrapeItem.first_seen > since)
    elif state == "changed":
        stmt = stmt.where(ScrapeItem.changed_at.is_not(None))
        if since is not None:
            stmt = stmt.where(ScrapeItem.changed_at > since)
    elif state == "gone":
        stmt = stmt.where(ScrapeItem.last_seen < ok_at) if ok_at else stmt.where(false())
    elif state == "current" and ok_at is not None:
        stmt = stmt.where(ScrapeItem.last_seen >= ok_at)
    stmt = stmt.order_by(ScrapeItem.first_seen.desc(), ScrapeItem.pos, ScrapeItem.key)
    if q.strip():
        needle = fold(q.strip())
        rows = [it for it in (await session.scalars(stmt)).all() if needle in _haystack(it)]
        total, page = len(rows), rows[offset : offset + limit]
    else:
        total = int(
            await session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
            or 0
        )
        page = list((await session.scalars(stmt.offset(offset).limit(limit))).all())
    return {
        "items": [sc.item_public(it, since, ok_at) for it in page],
        "total": total,
        "columns": sc.columns(job),
        "attrs": sc.column_attrs(job),
    }


@router.delete("/jobs/{job_id}/items", status_code=204)
async def clear(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    await session.execute(delete(ScrapeItem).where(ScrapeItem.job_id == job.id))
    job.last_ok_at = None
    await session.commit()
    return Response(status_code=204)


@router.get("/jobs/{job_id}/runs")
async def runs(job_id: uuid.UUID, user: Me, session: Session) -> dict[str, Any]:
    job = await _own(session, user, job_id)
    rows = await session.scalars(
        select(ScrapeRun).where(ScrapeRun.job_id == job.id).order_by(ScrapeRun.started_at.desc())
    )
    return {"items": [_run_public(r) for r in rows.all()]}


# --- exporteren ---------------------------------------------------------------------------------


async def _all_items(session, job: ScrapeJob) -> list[ScrapeItem]:
    return list(
        (
            await session.scalars(
                select(ScrapeItem)
                .where(ScrapeItem.job_id == job.id)
                .order_by(ScrapeItem.first_seen.desc(), ScrapeItem.pos, ScrapeItem.key)
            )
        ).all()
    )


def _filename(job: ScrapeJob, ext: str) -> str:
    base = "".join(c if c.isalnum() or c in "-_" else "-" for c in job.name).strip("-")
    return f"{base[:60] or 'webscraper'}.{ext}"


# Een cel die met = + - @ begint, is in Excel een formule (ook uit een CSV): een ' ervoor, behalve
# bij een getal (-12,50 of +32 470 12 34 56). Gegevens van een website zijn niet te vertrouwen.
_FORMULA = re.compile(r"^[=+\-@\t\r]")
_NUMBER = re.compile(r"^[+-]?[\d\s.,]*\d[\d\s.,]*%?$")


def _csv_cell(value: Any) -> str:
    text = sc.cell(value)
    return f"'{text}" if _FORMULA.match(text) and not _NUMBER.match(text) else text


@router.get("/jobs/{job_id}/export.csv")
async def export_csv(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    cols = sc.columns(job)
    ok_at = sc.aware(job.last_ok_at)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow([*(_csv_cell(c) for c in cols), "Gevonden", "Laatst gezien", "Verdwenen", "Pagina"])
    for it in await _all_items(session, job):
        values = sc.flat(it)
        gone = bool(ok_at and (sc.aware(it.last_seen) or ok_at) < ok_at)
        w.writerow(
            [
                *(_csv_cell(values.get(c)) for c in cols),
                sc.iso(it.first_seen),
                sc.iso(it.last_seen),
                "ja" if gone else "",
                _csv_cell(it.url),
            ]
        )
    name = _filename(job, "csv")
    return Response(
        "﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/jobs/{job_id}/export.json")
async def export_json(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    ok_at = sc.aware(job.last_ok_at)
    out = [sc.item_export(it, ok_at) for it in await _all_items(session, job)]
    name = _filename(job, "json")
    return Response(
        json.dumps(out, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.get("/jobs/{job_id}/export.xlsx")
async def export_xlsx(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    cols = sc.columns(job)
    ok_at = sc.aware(job.last_ok_at)
    rows: list[list[Any]] = []
    for it in await _all_items(session, job):
        values = sc.flat(it)
        gone = bool(ok_at and (sc.aware(it.last_seen) or ok_at) < ok_at)
        rows.append(
            [
                *(sc.cell(values.get(c)) for c in cols),
                sc.iso(it.first_seen),
                sc.iso(it.last_seen),
                "ja" if gone else "",
                it.url,
            ]
        )
    head = [*cols, "Gevonden", "Laatst gezien", "Verdwenen", "Pagina"]
    data = await asyncio.to_thread(xl.workbook, head, rows, job.name)
    return Response(
        data,
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{_filename(job, "xlsx")}"'},
    )


@router.post("/xlsx")
async def to_xlsx(body: XlsxIn, user: Me) -> Response:
    """De tabel van de snelle modus als Excel-bestand (de rijen komen van de browser)."""
    data = await asyncio.to_thread(xl.workbook, body.columns, body.rows, body.name or "webscraper")
    base = "".join(c if c.isalnum() or c in "-_" else "-" for c in body.name).strip("-")
    return Response(
        data,
        media_type=XLSX,
        headers={"Content-Disposition": f'attachment; filename="{base[:60] or "webscraper"}.xlsx"'},
    )


# --- sitemaps zoals WebScraper.io ---------------------------------------------------------------


def _counts(sitemap: sm.Sitemap, page: sm.Page, parent: str) -> dict[str, int]:
    """Hoeveel elementen elke selector op deze pagina vindt, binnen de elementen van zijn ouder
    (een selector onder een link werkt pas op de pagina erachter: die telt hier niet)."""
    counts: dict[str, int] = {}

    def walk(pid: str, els: list[wt.El], depth: int) -> None:
        for sel in sitemap.children(pid):
            if sel.query is None or (sel.id == pid and not sel.is_element):
                continue
            hits = [h for e in els for h in page.select(sel.query, e)]
            counts[sel.id] = counts.get(sel.id, 0) + len(hits)
            if sel.is_element and depth < 10 and sel.id != pid:
                walk(sel.id, hits[:500] if sel.multiple else hits[:1], depth + 1)
            if sel.is_pagination and sel.id != pid and depth < 10:
                walk(sel.id, [page.root], depth + 1)  # de eerste pagina hoort erbij

    walk(parent, [page.root], 0)
    return counts


@router.post("/sitemap/preview")
async def sitemap_preview(body: SitemapPreviewIn, user: Me) -> dict[str, Any]:
    """Eén pagina met een sitemap (zoals WebScraper.io): de records die hij hier maakt (onder
    `parent`: _root voor een start-adres, of de link die deze pagina opende), hoeveel elementen
    elke selector vindt, welke pagina's hij daarna zou openen en de koppen van elke tabel (om de
    kolommen voor te stellen). Bewaart niets."""
    try:
        url = sm.expand(sc.clean_urls([body.url])[0], 1)[0]
        headers = sc.clean_headers(body.headers)
        sitemap = sm.clean(body.selectors)
        if body.parent != sm.ROOT and body.parent not in sitemap.by_id:
            raise sm.SitemapError("selector_parent", body.parent)
    except (sc.ScrapeError, sx.SpecError) as e:
        raise _fail(e) from None
    out: dict[str, Any] = {
        "error": None,
        "url": url,
        "title": "",
        "records": [],
        "count": 0,
        "columns": sm.columns(body.selectors),
        "counts": {},
        "links": [],
        "tables": {},
    }
    try:
        page = await ws.fetch_page(url, sc.internet_only(), headers=headers)
    except ws.WatchError as e:
        return {**out, "error": e.code}

    def work() -> dict[str, Any]:
        records, tasks, _xml = sm.process(
            sitemap, sm.Task(page.url, body.parent), page.text, page.url
        )
        here = sm.Page(wt.parse_html(page.text), page.url)
        tables: dict[str, list[str]] = {}
        for sel in sitemap.selectors:
            found = here.select(sel.query, here.root) if sel.type == "SelectorTable" else []
            if found:
                tables[sel.id] = sm.table_headers(sel, found[0])
        return {
            "url": page.url,
            "title": wt.page_title(here.root),
            "records": records[:50],
            "count": len(records),
            "counts": _counts(sitemap, here, body.parent),
            "links": [{"url": t.url, "selector": t.parent} for t in tasks[:100]],
            "tables": tables,
        }

    out.update(await asyncio.to_thread(work))
    return out


def _webscraper(body: ConvertIn) -> dict[str, Any]:
    try:
        return sm.to_webscraper(
            body.name,
            body.urls,
            body.source,
            body.item,
            body.fields,
            body.next,
            body.max_pages,
            body.detail_field,
            body.detail_fields,
        )
    except sx.SpecError as e:
        raise _fail(e) from None


@router.post("/sitemap/convert")
async def sitemap_convert(body: ConvertIn, user: Me) -> dict[str, Any]:
    """Een (nog niet bewaarde) opdracht als sitemap van WebScraper.io: zo begint de editor van de
    regels-modus met wat er al stond."""
    return _webscraper(body)


@router.get("/jobs/{job_id}/sitemap.json")
async def job_sitemap(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    """De opdracht als sitemap voor WebScraper.io (Import Sitemap): een sitemap zoals hij is,
    een gewone opdracht omgezet (items, velden, volgende pagina, detailpagina)."""
    job = await _own(session, user, job_id)
    data = _webscraper(
        ConvertIn.model_construct(
            name=job.name,
            urls=list(job.urls or []),
            source=job.source,
            item=job.item,
            fields=list(job.fields or []),
            next=job.next,
            max_pages=job.max_pages,
            detail_field=job.detail_field,
            detail_fields=list(job.detail_fields or []),
        )
    )
    name = _filename(job, "json").removesuffix(".json")
    return Response(
        json.dumps(data, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}-sitemap.json"'},
    )


# --- feed ---------------------------------------------------------------------------------------


@router.get("/jobs/{job_id}/feed")
async def get_feed(job_id: uuid.UUID, user: Me, session: Session) -> dict[str, str | None]:
    job = await _own(session, user, job_id)
    return {"key": job.feed_key}


@router.post("/jobs/{job_id}/feed")
async def new_feed(job_id: uuid.UUID, user: Me, session: Session) -> dict[str, str | None]:
    """Een nieuwe sleutel; het vorige adres werkt meteen niet meer."""
    job = await _own(session, user, job_id)
    job.feed_key = secrets.token_urlsafe(24)
    await session.commit()
    return {"key": job.feed_key}


@router.delete("/jobs/{job_id}/feed", status_code=204)
async def stop_feed(job_id: uuid.UUID, user: Me, session: Session) -> Response:
    job = await _own(session, user, job_id)
    job.feed_key = None
    await session.commit()
    return Response(status_code=204)


def _missing() -> Response:
    return Response("Niet gevonden\n", status_code=404, media_type="text/plain; charset=utf-8")


def _title_link(job: ScrapeJob, it: ScrapeItem) -> tuple[str, str]:
    values = sc.flat(it)
    attrs = sc.column_attrs(job)
    title = next(
        (
            sc.cell(values.get(n))
            for n in sc.columns(job)
            if attrs.get(n) not in ("href", "src") and sc.cell(values.get(n)).strip()
        ),
        "",
    )
    link = next(
        (
            sc.cell(values.get(n))
            for n in sc.columns(job)
            if attrs.get(n) == "href" and ws.URL.match(sc.cell(values.get(n)))
        ),
        it.url,
    )
    return title[:300] or "Item", link


@router.api_route("/feed/{name}", methods=["GET", "HEAD"], include_in_schema=False)
async def feed(name: str, session: Session, key: str = "") -> Response:
    stem, _, ext = name.rpartition(".")
    if ext not in ("xml", "json") or not key:
        return _missing()
    try:
        job_id = uuid.UUID(stem)
    except ValueError:
        return _missing()
    job = await session.get(ScrapeJob, job_id)
    if job is None or not job.feed_key or not hmac.compare_digest(job.feed_key, key):
        return _missing()
    rows = list(
        (
            await session.scalars(
                select(ScrapeItem)
                .where(ScrapeItem.job_id == job.id)
                .order_by(ScrapeItem.first_seen.desc(), ScrapeItem.pos, ScrapeItem.key)
                .limit(FEED_ITEMS)
            )
        ).all()
    )
    cols = sc.columns(job)
    home = (job.urls or [""])[0]
    headers = {"Cache-Control": "private, max-age=300"}
    if ext == "json":
        items = []
        for it in rows:
            title, link = _title_link(job, it)
            values = sc.flat(it)
            items.append(
                {
                    "id": str(it.id),
                    "url": link,
                    "title": title,
                    "content_text": "\n".join(f"{c}: {sc.cell(values.get(c))}" for c in cols),
                    "date_published": sc.iso(it.first_seen),
                    **({"date_modified": sc.iso(it.changed_at)} if it.changed_at else {}),
                    "_fields": values,
                }
            )
        body = {
            "version": "https://jsonfeed.org/version/1.1",
            "title": job.name,
            "home_page_url": home,
            "items": items,
        }
        return Response(
            json.dumps(body, ensure_ascii=False),
            media_type="application/feed+json; charset=utf-8",
            headers=headers,
        )
    out = [
        '<?xml version="1.0" encoding="utf-8"?>',
        '<rss version="2.0"><channel>',
        f"<title>{xml_escape(job.name)}</title>",
        f"<link>{xml_escape(home)}</link>",
        f"<description>{xml_escape('Webscraper: ' + job.name)}</description>",
    ]
    for it in rows:
        title, link = _title_link(job, it)
        values = sc.flat(it)
        html = "".join(
            f"<p><b>{html_escape(c)}</b>: {html_escape(sc.cell(values.get(c)))}</p>" for c in cols
        )
        out += [
            "<item>",
            f"<title>{xml_escape(title)}</title>",
            f"<link>{xml_escape(link)}</link>",
            f'<guid isPermaLink="false">{it.id}</guid>',
            f"<pubDate>{format_datetime(sc.aware(it.first_seen), usegmt=True)}</pubDate>",
            f"<description>{xml_escape(html)}</description>",
            "</item>",
        ]
    out.append("</channel></rss>")
    return Response(
        "\n".join(out), media_type="application/rss+xml; charset=utf-8", headers=headers
    )


# --- voorbeeld ----------------------------------------------------------------------------------


def _kind(page: ws.Fetched) -> str:
    start = page.text.lstrip()[:1]
    return "json" if "json" in page.ctype.lower() or start in ("{", "[") else "html"


@router.post("/preview")
async def preview(body: PreviewIn, user: Me) -> dict[str, Any]:
    """Eén pagina ophalen en tonen wat de opdracht ervan maakt (de eerste 20 items), met
    voorstellen voor de items en de velden. Bewaart niets."""
    try:
        url = sc.clean_urls([body.url])[0]
        headers = sc.clean_headers(body.headers)
        spec = sx.make_spec(body.source, body.item, body.fields, body.next) if body.fields else None
        details = (
            sx.clean_fields(body.detail_fields, body.source, allow_empty=True)
            if body.detail_field
            else []
        )
    except (sc.ScrapeError, sx.SpecError) as e:
        raise _fail(e) from None
    only = sc.internet_only()
    content = body.body.replace("{page}", "1") if body.method == "POST" and body.body else None
    out: dict[str, Any] = {
        "error": None,
        "kind": None,
        "title": "",
        "items": [],
        "count": 0,
        "found": 0,
        "next_url": None,
        "suggestions": None,
        "detail": None,
    }
    try:
        page = await ws.fetch_page(
            sx.page_url(url, 1), only, method=body.method, content=content, headers=headers
        )
    except ws.WatchError as e:
        return {**out, "error": e.code}
    out["kind"] = _kind(page)

    def work() -> dict[str, Any]:
        result: dict[str, Any] = {}
        if spec is not None:
            ex = sx.extract(page.text, page.url, spec)
            result.update(
                items=ex.items[:20],
                count=len(ex.items),
                found=ex.found,
                next_url=ex.next_url,
                title=ex.title,
            )
        if body.suggest:
            result["suggestions"] = sx.suggest(page.text, body.source, body.item)
        return result

    try:
        out.update(await asyncio.to_thread(work))
    except sx.SpecError as e:
        return {**out, "error": e.code}
    if details and out["items"]:
        link = out["items"][0].get(body.detail_field)
        link = link[0] if isinstance(link, list) and link else link
        if isinstance(link, str) and ws.URL.match(link):
            try:
                sub = await ws.fetch_page(link, only, headers=headers)
                out["detail"] = await asyncio.to_thread(
                    sx.detail, sub.text, sub.url, body.source, details
                )
            except ws.WatchError as e:
                out["detail"] = {"_error": e.code}
            except sx.SpecError as e:
                out["detail"] = {"_error": e.code}
    return out


# --- snel scrapen --------------------------------------------------------------------------------


def _instant(text: str, url: str, kind: str, body: InstantIn) -> dict[str, Any]:
    """Het werk van /instant (in een thread): herkennen of, met een vaste opzet, gewoon
    uithalen."""
    fixed = bool(body.columns)
    if kind == "json":
        data = sx.parse_json(text)
        if fixed:
            spec = sx.make_spec("json", body.item, si.fields_of(body.columns), body.next)
            ex = sx.extract(text, url, spec)
            nxt = {"selector": body.next, "url": ex.next_url, "text": ""} if ex.next_url else None
            return {"rows": ex.items, "found": ex.found, "next": nxt, "item": body.item,
                    "columns": body.columns}  # fmt: skip
        tables = si.json_tables(data)
        if not tables and not body.item:
            return {"error": "no_table"}
        pick = min(body.pick, len(tables) - 1) if tables and not body.item else -1
        path = body.item or tables[pick]["selector"]
        columns = si.json_columns(data, path)
        if not columns:
            return {"error": "empty" if body.item else "no_table", "tables": tables, "pick": pick,
                    "item": path}  # fmt: skip
        nxt_path = si.json_next(data)
        spec = sx.make_spec("json", path, si.fields_of(columns), nxt_path)
        ex = sx.extract(text, url, spec)
        nxt = {"selector": nxt_path, "url": ex.next_url, "text": ""} if ex.next_url else None
        return {
            "tables": tables,
            "pick": pick,
            "item": path,
            "columns": [c.public() for c in columns],
            "rows": ex.items,
            "found": ex.found,
            "next": nxt,
            "next_candidates": [nxt] if nxt else [],
        }
    if fixed:
        spec = sx.make_spec("html", body.item, si.fields_of(body.columns), body.next)
        ex = sx.extract(text, url, spec)
        nxt = {"selector": body.next, "url": ex.next_url, "text": ""} if ex.next_url else None
        return {"title": ex.title, "rows": ex.items, "found": ex.found, "next": nxt,
                "item": body.item, "columns": body.columns}  # fmt: skip
    root = wt.parse_html(text)
    page = si.Page(root)
    title = wt.page_title(root)
    found = si.find_tables(page, url)
    candidates = si.find_next(page, url, url)
    if body.item:
        # Een eigen selector voor de rijen: de kolommen zoals bij het herkennen
        own = si.table_for(page, body.item, url)
        if own is None or not own.columns:
            return {"error": "empty", "title": title, "tables": [t.public() for t in found],
                    "pick": -1, "item": body.item, "next_candidates": candidates}  # fmt: skip
        chosen, pick = own, -1
    elif not found:
        return {"error": "no_table", "title": title, "next_candidates": candidates}
    else:
        pick = min(body.pick, len(found) - 1)
        chosen = found[pick]
    return {
        "title": title,
        "tables": [t.public() for t in found],
        "pick": pick,
        "item": chosen.selector,
        "columns": [c.public() for c in chosen.columns],
        "rows": si.rows_of(chosen, url),
        "found": len(chosen.rows),
        "next": candidates[0] if candidates else None,
        "next_candidates": candidates,
    }


@router.post("/instant")
async def instant(body: InstantIn, user: Me) -> dict[str, Any]:
    """Snel scrapen, zonder instellen (zoals Instant Data Scraper): haalt de pagina op (of neemt
    de HTML van de bladwijzer), zoekt de lijsten en tabellen en geeft de rijen van de beste (of
    van `pick`), met de link naar de volgende pagina. Met `columns` (en `item`, `next`) doet hij
    wat een opdracht zou doen: zo haalt de browser de volgende pagina's op. Bewaart niets."""
    try:
        url = sc.clean_urls([body.url])[0]
        headers = sc.clean_headers(body.headers)
    except sc.ScrapeError as e:
        raise _fail(e) from None
    out: dict[str, Any] = {
        "error": None,
        "kind": "html",
        "url": url,
        "title": "",
        "tables": [],
        "pick": 0,
        "item": "",
        "columns": [],
        "rows": [],
        "found": 0,
        "next": None,
        "next_candidates": [],
    }
    if body.html is not None:
        text, final = body.html, url
        kind = "json" if body.html.lstrip()[:1] in ("{", "[") else "html"
    else:
        try:
            page = await ws.fetch_page(url, sc.internet_only(), headers=headers)
        except ws.WatchError as e:
            return {**out, "error": e.code}
        text, final, kind = page.text, page.url, _kind(page)
    out.update(kind=kind, url=final)
    try:
        out.update(await asyncio.to_thread(_instant, text, final, kind, body))
    except sx.SpecError as e:
        if e.code in ("not_json",):
            return {**out, "error": e.code}
        raise _fail(e) from None
    return out


# --- opzet exporteren en overnemen --------------------------------------------------------------


@router.get("/definitions")
async def definitions(user: Me, session: Session) -> Response:
    jobs = (
        await session.scalars(
            select(ScrapeJob).where(ScrapeJob.user_id == user.id).order_by(ScrapeJob.name)
        )
    ).all()
    body = {"webscraper": 1, "jobs": [sc.definition(j) for j in jobs]}
    return Response(
        json.dumps(body, ensure_ascii=False, indent=2),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="webscraper-opdrachten.json"'},
    )


@router.post("/definitions")
async def import_definitions(
    body: DefinitionsIn, user: Me, session: Session, settings: Cfg
) -> dict[str, Any]:
    """Opdrachten uit een bestand van GET /definitions (van hier of van een ander platform).
    Een opdracht die niet klopt, wordt overgeslagen (met de reden)."""
    added = 0
    errors: list[dict[str, str]] = []
    for entry in body.jobs:
        name = str(entry.get("name") or entry.get("_id") or "")[:200]
        try:
            if sm.is_webscraper(entry):  # een sitemap van WebScraper.io
                entry = sm.from_webscraper(entry)
            allowed = {k: v for k, v in entry.items() if k in JobIn.model_fields and k != "headers"}
            data = _job_data(JobIn.model_validate({**allowed, "paused": True}))
            await sc.create(session, settings, user.id, data)
            added += 1
        except (sc.ScrapeError, sx.SpecError) as e:
            await session.rollback()
            errors.append({"name": name, "code": e.code})
        except ValueError:
            errors.append({"name": name, "code": "invalid_input"})
    return {"added": added, "errors": errors}
