"""De torrentsites van Prowlarr op /beheer → Downloaden (app/arr/indexers.py), zodat de aparte
pagina van Prowlarr (poort 9696) niet meer nodig is.

GET    /api/v1/admin/arr/indexers                     → [SiteOut]
GET    /api/v1/admin/arr/indexers/catalog?q=          → [DefinitionOut] (hooguit 50)
GET    /api/v1/admin/arr/indexers/catalog/{key}/fields → [FieldOut]
POST   /api/v1/admin/arr/indexers                     AddIn → 201 SiteOut | 422 arr_indexer_invalid
GET    /api/v1/admin/arr/indexers/{id}/fields         → [FieldOut]
PUT    /api/v1/admin/arr/indexers/{id}                ChangeIn → 204 | 422 arr_indexer_invalid
POST   /api/v1/admin/arr/indexers/{id}/test           → TestOut (ok of de redenen van Prowlarr)
POST   /api/v1/admin/arr/indexers/test                → [TestOut] (alle sites die aan staan)
DELETE /api/v1/admin/arr/indexers/{id}                → 204

Alleen beheerders. Zonder Prowlarr: 409 arr_torrents_off, behalve de lijst: die is dan leeg
(installatietest 14/12: Beheer → Downloaden gaf op een verse installatie een mislukte call).
Een geheim veld (wachtwoord, sleutel, cookie) komt nooit terug in een antwoord, alleen
`is_set`; leeg laten bij bewaren houdt het oude.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.arr import indexers, prowlarr
from app.arr import settings as arr_settings
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.routers.admin_arr import _link_error
from app.security import AdminUser

router = APIRouter(prefix="/api/v1/admin/arr/indexers", tags=["beheer"])
Config = Annotated[Settings, Depends(get_settings)]


class SiteOut(BaseModel):
    id: int
    name: str
    definition: str
    enable: bool
    privacy: str
    failing: bool
    failing_until: str | None


class DefinitionOut(BaseModel):
    key: str
    name: str
    description: str
    language: str
    privacy: str


class OptionOut(BaseModel):
    value: Any
    name: str


class FieldOut(BaseModel):
    name: str
    label: str
    help: str | None
    type: str
    secret: bool
    value: Any
    is_set: bool
    advanced: bool
    options: list[OptionOut]


class AddIn(BaseModel):
    definition: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=200)
    fields: dict[str, Any] = Field(default_factory=dict, max_length=100)


class ChangeIn(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    enable: bool | None = None
    fields: dict[str, Any] | None = Field(default=None, max_length=100)


class TestOut(BaseModel):
    id: int
    ok: bool
    reasons: list[str]


def _error(exc: prowlarr.ProwlarrError):
    if isinstance(exc, prowlarr.ProwlarrInvalid):
        return fail(422, "arr_indexer_invalid", str(exc), reason=str(exc))
    return _link_error(exc)


async def _conf(session, settings: Settings) -> arr_settings.ProwlarrConf:
    conf = await arr_settings.load_prowlarr(session, settings)
    if conf is None:
        raise fail(409, "arr_torrents_off", "Stel eerst Prowlarr in op /beheer → Downloaden")
    return conf


def _site(s: indexers.Site) -> SiteOut:
    return SiteOut(**s.__dict__)


@router.get("", response_model=list[SiteOut])
async def listing(admin: AdminUser, session: Session, settings: Config):
    # Nog geen Prowlarr ingesteld: geen sites, geen fout (de rest van de pagina zegt al wat er
    # nog moet gebeuren)
    conf = await arr_settings.load_prowlarr(session, settings)
    if conf is None:
        return []
    try:
        async with arr_settings.http_client() as client:
            return [_site(s) for s in await indexers.listing(client, conf.url, conf.key)]
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None


@router.get("/catalog", response_model=list[DefinitionOut])
async def catalog(
    admin: AdminUser,
    session: Session,
    settings: Config,
    q: Annotated[str, Query(max_length=100)] = "",
):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            all_defs = await indexers.schema(client, conf.url, conf.key)
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    return [DefinitionOut(**d.__dict__) for d in indexers.search_definitions(all_defs, q)]


@router.get("/catalog/{key}/fields", response_model=list[FieldOut])
async def catalog_fields(key: str, admin: AdminUser, session: Session, settings: Config):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            found = indexers.find_definition(await indexers.schema(client, conf.url, conf.key), key)
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    if found is None:
        raise fail(404, "not_found", "Prowlarr kent deze site niet")
    return indexers.fields_of(found)


@router.post("", status_code=201, response_model=SiteOut)
async def add(body: AddIn, admin: AdminUser, session: Session, settings: Config):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            site = await indexers.add(
                client, conf.url, conf.key, body.definition, body.fields, body.name
            )
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    return _site(site)


@router.post("/test", response_model=list[TestOut])
async def test_all(admin: AdminUser, session: Session, settings: Config):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            found = await indexers.test_all(client, conf.url, conf.key)
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    return [TestOut(id=i, ok=not reasons, reasons=reasons) for i, reasons in found.items()]


@router.get("/{site_id}/fields", response_model=list[FieldOut])
async def fields(site_id: int, admin: AdminUser, session: Session, settings: Config):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            return indexers.fields_of(await indexers.get(client, conf.url, conf.key, site_id))
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None


@router.put("/{site_id}", status_code=204)
async def change(
    site_id: int, body: ChangeIn, admin: AdminUser, session: Session, settings: Config
):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            await indexers.update(
                client,
                conf.url,
                conf.key,
                site_id,
                values=body.fields,
                name=body.name,
                enable=body.enable,
            )
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    return Response(status_code=204)


@router.post("/{site_id}/test", response_model=TestOut)
async def test(site_id: int, admin: AdminUser, session: Session, settings: Config):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            await indexers.test(client, conf.url, conf.key, site_id)
    except prowlarr.ProwlarrInvalid as exc:
        return TestOut(id=site_id, ok=False, reasons=exc.reasons or [str(exc)])
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    return TestOut(id=site_id, ok=True, reasons=[])


@router.delete("/{site_id}", status_code=204)
async def remove(site_id: int, admin: AdminUser, session: Session, settings: Config):
    conf = await _conf(session, settings)
    try:
        async with arr_settings.http_client() as client:
            await indexers.remove(client, conf.url, conf.key, site_id)
    except prowlarr.ProwlarrError as exc:
        raise _error(exc) from None
    return Response(status_code=204)
