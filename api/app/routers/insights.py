"""Inzichten (plugin `inzichten`, docs/inzichten.md): bronnen, vragen en dashboards.

GET    /api/v1/insights/sources            → [SourceOut] (wat deze gebruiker mag zien)
POST   /api/v1/insights/query              Query → Result | 403 insights_admin_only | 422 …
POST   /api/v1/insights/queries            {"queries": [Query]} → {"results": [Result | Fout]}
GET    /api/v1/insights/file-sources/{node_id}  → SourceOut van een eigen CSV/xlsx (datasets.py)
POST   /api/v1/insights/dashboards/from-file    {"node_id"} → 201 DashboardOut met eerste tegels
GET    /api/v1/insights/dashboards         → [DashboardSummary] (standaard, eigen, gedeeld)
GET    /api/v1/insights/dashboards/{id}    → DashboardOut | 404 insights_dashboard_not_found
POST   /api/v1/insights/dashboards         DashboardIn (+ copy_of) → 201 DashboardOut
PUT    /api/v1/insights/dashboards/{id}    DashboardIn → DashboardOut (alleen de eigenaar)
DELETE /api/v1/insights/dashboards/{id}    → 204 (alleen de eigenaar)
GET    /api/v1/insights/alerts             → AlertsOut (beheerder): drempels en wat overschreden is
PUT    /api/v1/insights/alerts             {"rules": [Rule]} → AlertsOut (beheerder)

Alleen gekoppeld als de plugin aan staat (app/plugins/runtime.py). Een gewone gebruiker ziet
alleen zijn eigen gegevens; Systeem, Taken, Downloads en Beveiliging zijn voor de beheerder.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail, wants_english
from app.insights import alerts, datasets, sources
from app.insights import dashboards as dash
from app.insights import query as iq
from app.models import InsightDashboard, User
from app.security import AdminUser, CurrentUser

router = APIRouter(prefix="/api/v1/insights", tags=["inzichten"])
Conf = Annotated[Settings, Depends(get_settings)]


# --- Bronnen -------------------------------------------------------------------------------


class Field_(BaseModel):
    key: str
    label: str
    label_en: str
    unit: str | None = None


class SourceOut(BaseModel):
    key: str
    label: str
    label_en: str
    admin: bool
    all_time: bool
    per_user: bool
    measures: list[Field_]
    dims: list[Field_]
    # Alleen bij een eigen bestand: of er datums zijn (per tijd) en of het ingekort is
    time: bool = True
    truncated: bool = False


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(user: CurrentUser) -> list[SourceOut]:
    return [
        SourceOut(
            key=s.key,
            label=s.label,
            label_en=s.label_en,
            admin=s.admin,
            all_time=s.all_time,
            per_user=s.owner is not None,
            measures=[
                Field_(key=m.key, label=m.label, label_en=m.label_en, unit=m.unit)
                for m in s.measures
            ],
            dims=[Field_(key=d.key, label=d.label, label_en=d.label_en) for d in s.dims],
        )
        for s in sources.visible(user.role == "admin")
    ]


@router.get("/file-sources/{node_id}", response_model=SourceOut)
async def file_source(
    node_id: str, user: CurrentUser, session: Session, settings: Conf
) -> SourceOut:
    key = datasets.PREFIX + node_id
    table = await datasets.load(session, settings, user, key)
    return SourceOut(
        key=key,
        label=table.name,
        label_en=table.name,
        admin=False,
        all_time=True,
        per_user=False,
        measures=[Field_(**m) for m in datasets.measures(table)],
        dims=[Field_(**d) for d in datasets.dims(table)],
        time=table.time_col is not None,
        truncated=table.truncated,
    )


# --- Vragen --------------------------------------------------------------------------------


@router.post("/query", response_model=iq.Result)
async def run_query(q: iq.Query, user: CurrentUser, session: Session, settings: Conf) -> iq.Result:
    return await iq.cached(session, q, user, settings.timezone, settings)


class QueriesIn(BaseModel):
    queries: list[iq.Query] = Field(max_length=dash.MAX_TILES)


class QueryError(BaseModel):
    code: str
    message: str


class QueriesOut(BaseModel):
    results: list[iq.Result | QueryError]


@router.post("/queries", response_model=QueriesOut)
async def run_queries(
    body: QueriesIn, user: CurrentUser, session: Session, settings: Conf
) -> QueriesOut:
    """Alle tegels van een dashboard in één verzoek. Een tegel die faalt, geeft zijn fout;
    de rest gewoon zijn antwoord."""
    out: list[iq.Result | QueryError] = []
    for q in body.queries:
        try:
            out.append(await iq.cached(session, q, user, settings.timezone, settings))
        except HTTPException as e:
            detail = e.detail if isinstance(e.detail, dict) else {}
            out.append(
                QueryError(
                    code=detail.get("code", "error"), message=detail.get("message", str(e.detail))
                )
            )
    return QueriesOut(results=out)


# --- Dashboards ----------------------------------------------------------------------------


class DashboardSummary(BaseModel):
    id: str
    name: str
    standard: bool
    shared: bool
    mine: bool


class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    tiles: list[dash.Tile] = Field(default_factory=list, max_length=dash.MAX_TILES)
    filters: dash.Filters = Field(default_factory=dash.Filters)
    shared: bool = False


class DashboardNew(DashboardIn):
    tiles: list[dash.Tile] = Field(default_factory=list, max_length=dash.MAX_TILES)
    copy_of: str | None = Field(default=None, max_length=40)


class DashboardOut(BaseModel):
    id: str
    name: str
    standard: bool
    shared: bool
    mine: bool
    tiles: list[dash.Tile]
    filters: dash.Filters
    updated_at: datetime | None = None


def _std(item: dash.Standard) -> DashboardOut:
    return DashboardOut(
        id=item.id,
        name=item.name,
        standard=True,
        shared=True,
        mine=False,
        tiles=item.tiles,
        filters=item.filters,
    )


def _out(row: InsightDashboard, user: User) -> DashboardOut:
    return DashboardOut(
        id=str(row.id),
        name=row.name,
        standard=False,
        shared=row.shared,
        mine=row.owner_id == user.id,
        tiles=[dash.Tile.model_validate(t) for t in row.tiles or []],
        filters=dash.Filters.model_validate(row.filters or {}),
        updated_at=row.updated_at,
    )


def _not_found() -> HTTPException:
    return fail(404, "insights_dashboard_not_found", "Dashboard niet gevonden")


async def _check_tiles(session: Any, tiles: list[dash.Tile], user: User) -> None:
    """Elke tegel vraagt iets dat bestaat en dat deze gebruiker mag zien. Bij een eigen bestand:
    alleen of hij het bestand mag zien (maat en indeling toetst de vraag zelf)."""
    for tile in tiles:
        if tile.query.source.startswith(datasets.PREFIX):
            await datasets.node_of(session, user, tile.query.source)
        else:
            iq.check(tile.query, user)


async def _visible(session: Any, user: User, dashboard_id: str) -> InsightDashboard:
    try:
        key = uuid.UUID(dashboard_id)
    except ValueError:
        raise _not_found() from None
    row = await session.get(InsightDashboard, key)
    if row is None or (row.owner_id != user.id and not row.shared):
        raise _not_found()
    return row


async def _mine(session: Any, user: User, dashboard_id: str) -> InsightDashboard:
    row = await _visible(session, user, dashboard_id)
    if row.owner_id != user.id:
        raise fail(403, "insights_not_owner", "Alleen wie het dashboard maakte, kan het wijzigen")
    return row


def _shared(body: DashboardIn, user: User) -> bool:
    if body.shared and user.role != "admin":
        raise fail(403, "insights_share_admin_only", "Alleen de beheerder kan een dashboard delen")
    return body.shared


@router.get("/dashboards", response_model=list[DashboardSummary])
async def list_dashboards(
    request: Request, user: CurrentUser, session: Session
) -> list[DashboardSummary]:
    found = [
        DashboardSummary(id=s.id, name=s.name, standard=True, shared=True, mine=False)
        for s in dash.standard_for(user.role == "admin", wants_english(request))
    ]
    rows = (
        await session.scalars(
            select(InsightDashboard)
            .where(or_(InsightDashboard.owner_id == user.id, InsightDashboard.shared))
            .order_by(InsightDashboard.name)
        )
    ).all()
    found.extend(
        DashboardSummary(
            id=str(r.id), name=r.name, standard=False, shared=r.shared, mine=r.owner_id == user.id
        )
        for r in rows
    )
    return found


@router.get("/dashboards/{dashboard_id}", response_model=DashboardOut)
async def get_dashboard(
    dashboard_id: str, request: Request, user: CurrentUser, session: Session
) -> DashboardOut:
    for item in dash.standard_for(user.role == "admin", wants_english(request)):
        if item.id == dashboard_id:
            return _std(item)
    return _out(await _visible(session, user, dashboard_id), user)


@router.post("/dashboards", response_model=DashboardOut, status_code=201)
async def create_dashboard(
    body: DashboardNew, request: Request, user: CurrentUser, session: Session
) -> DashboardOut:
    count = await session.scalar(
        select(func.count())
        .select_from(InsightDashboard)
        .where(InsightDashboard.owner_id == user.id)
    )
    if (count or 0) >= dash.MAX_DASHBOARDS:
        raise fail(409, "insights_too_many", "Te veel dashboards", max=dash.MAX_DASHBOARDS)
    tiles, filters = body.tiles, body.filters
    if body.copy_of is not None:
        source = await get_dashboard(body.copy_of, request, user, session)
        tiles = tiles or source.tiles
        if body.filters == dash.Filters():
            filters = source.filters
    await _check_tiles(session, tiles, user)
    now = datetime.now(UTC)
    row = InsightDashboard(
        owner_id=user.id,
        name=body.name,
        shared=_shared(body, user),
        tiles=[t.model_dump(mode="json") for t in tiles],
        filters=filters.model_dump(mode="json"),
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.commit()
    return _out(row, user)


class FromFile(BaseModel):
    node_id: uuid.UUID


@router.post("/dashboards/from-file", response_model=DashboardOut, status_code=201)
async def dashboard_from_file(
    body: FromFile, request: Request, user: CurrentUser, session: Session, settings: Conf
) -> DashboardOut:
    """Een nieuw eigen dashboard voor een CSV- of Excel-bestand, met een eerste set tegels."""
    key = datasets.PREFIX + str(body.node_id)
    table = await datasets.load(session, settings, user, key)
    name = table.name.rsplit(".", 1)[0][:100] or table.name[:100]
    tiles = [dash.Tile.model_validate(t) for t in datasets.default_tiles(table, key)]
    return await create_dashboard(
        DashboardNew(name=name, tiles=tiles, filters=dash.Filters(hours=None)),
        request,
        user,
        session,
    )


@router.put("/dashboards/{dashboard_id}", response_model=DashboardOut)
async def update_dashboard(
    dashboard_id: str, body: DashboardIn, user: CurrentUser, session: Session
) -> DashboardOut:
    row = await _mine(session, user, dashboard_id)
    await _check_tiles(session, body.tiles, user)
    row.name = body.name
    row.shared = _shared(body, user)
    row.tiles = [t.model_dump(mode="json") for t in body.tiles]
    row.filters = body.filters.model_dump(mode="json")
    row.updated_at = datetime.now(UTC)
    await session.commit()
    return _out(row, user)


@router.delete("/dashboards/{dashboard_id}", status_code=204)
async def delete_dashboard(dashboard_id: str, user: CurrentUser, session: Session) -> Response:
    row = await _mine(session, user, dashboard_id)
    await session.delete(row)
    await session.commit()
    return Response(status_code=204)


# --- Monitoring (drempels) -----------------------------------------------------------------


class AlertsIn(BaseModel):
    rules: list[alerts.Rule] = Field(max_length=alerts.MAX_RULES)


class AlertsOut(BaseModel):
    rules: list[alerts.Rule]
    firing: list[alerts.Firing]


@router.get("/alerts", response_model=AlertsOut)
async def get_alerts(admin: AdminUser, session: Session) -> AlertsOut:
    return AlertsOut(rules=await alerts.rules(session), firing=await alerts.firing(session))


@router.put("/alerts", response_model=AlertsOut)
async def put_alerts(body: AlertsIn, admin: AdminUser, session: Session) -> AlertsOut:
    ids = [r.id for r in body.rules]
    if len(set(ids)) != len(ids):
        raise fail(422, "insights_rule_duplicate", "Twee regels met dezelfde id")
    await alerts.save_rules(session, body.rules)
    await session.commit()
    return await get_alerts(admin, session)
