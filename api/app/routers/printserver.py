"""Printers (plugin printserver, docs/printserver.md): verbinden, printen en beheren.

Voor iedereen die ingelogd is:
GET    /api/v1/printserver                 → de printers waarop je mag printen, met de adressen
GET    /api/v1/printserver/jobs            → je opdrachten (beheerder: ?all=true voor alle)
DELETE /api/v1/printserver/jobs/{id}       → een opdracht annuleren (eigen, of beheerder)
POST   /api/v1/printserver/print           → een bestand uit Bestanden printen

Beheerder:
GET    /api/v1/admin/printserver           → printers, stand van CUPS en de poorten, gebruikers
PUT    /api/v1/admin/printserver/printers/{naam}   → printer toevoegen of wijzigen
DELETE /api/v1/admin/printserver/printers/{naam}
POST   /api/v1/admin/printserver/printers/{naam}/test  → testpagina
GET    /api/v1/admin/printserver/drivers?q=        → drivers (PPD's) die CUPS kent
POST   /api/v1/admin/printserver/ppd               → een eigen PPD uploaden
POST   /api/v1/admin/printserver/discover          → printers in het netwerk zoeken (mDNS)
POST   /api/v1/admin/printserver/probe             → een adres nakijken (IPP Everywhere?)
POST   /api/v1/admin/printserver/apply             → alles opnieuw in CUPS zetten
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import anyio
import httpx
from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import plugins
from app.config import Settings, get_settings
from app.db import Session
from app.errors import fail
from app.models import Group, User
from app.printserver import config, ipp, serve, testpage
from app.printserver.cups import CupsError, Unreachable
from app.routers.files import get_tree_access
from app.security import AdminUser, CurrentUser, client_ip
from app.storage import BlobStore

router = APIRouter(prefix="/api/v1/printserver", tags=["printserver"])
admin = APIRouter(prefix="/api/v1/admin/printserver", tags=["beheer"])
Conf = Annotated[Settings, Depends(get_settings)]

PRINTABLE = {
    "application/pdf",
    "application/postscript",
    "text/plain",
    "image/jpeg",
    "image/png",
    "image/gif",
    "image/tiff",
    "image/bmp",
    "image/pwg-raster",
    "image/urf",
}
PPD_MAX = 4 * 1024 * 1024
DISCOVER_S = 6.0


def _running() -> serve.Running:
    run = serve.RUNNING
    if run is None:
        raise fail(503, "printserver_starting", "De printserver start nog; probeer het zo opnieuw")
    return run


def _cups_error(e: CupsError):
    if isinstance(e, Unreachable):
        return fail(
            503, "cups_unreachable", "CUPS is niet bereikbaar: draait de container printserver?"
        )
    return fail(502, "cups_error", str(e))


def _host(settings: Settings, request: Request) -> str:
    state = plugins.current()
    opts = plugins.options_of(state, serve.PLUGIN)
    address = str(opts.get("address") or "").strip()
    return address or plugins.lan_host(settings, state, request.url.hostname)


# -- voor iedereen ---------------------------------------------------------------------------------


class Urls(BaseModel):
    ipp: str = ""
    ipps: str = ""
    smb: str = ""
    lpd: str = ""
    raw: str = ""


class PrinterOut(BaseModel):
    name: str
    info: str
    location: str
    state: str = "unknown"
    state_message: str = ""
    jobs: int = 0
    needs_login: bool
    may_print: bool
    default: bool
    color: bool | None = None
    duplex: bool | None = None
    urls: Urls


class PrintersOut(BaseModel):
    host: str
    running: bool
    cups: bool
    printers: list[PrinterOut]


@router.get("", response_model=PrintersOut)
async def list_printers(user: CurrentUser, session: Session, settings: Conf, request: Request):
    who = await config.who_of(session, user, client_ip(request))
    conf = await config.load(session)
    host = _host(settings, request)
    opts = plugins.options_of(await plugins.read(session), serve.PLUGIN)
    ipp_port = int(opts.get("ipp_port") or 0)
    lpd_port = int(opts.get("lpd_port") or 0)
    states: dict[str, dict[str, Any]] = {}
    run = serve.RUNNING
    if run is not None and serve.STATUS.cups:
        try:
            states = {str(p.get("printer-name")): p for p in await run.cups.printers()}
        except CupsError:
            states = {}
    out = []
    for p in conf.printers:
        allowed = config.may_print(p, who)
        if not allowed and not who.admin:
            continue
        port = "" if ipp_port in (631, 0) else f":{ipp_port}"
        urls = Urls()
        if host:
            if p.ipp and ipp_port:
                urls.ipp = f"ipp://{host}{port}/printers/{p.name}"
                urls.ipps = f"ipps://{host}{port}/printers/{p.name}"
            if p.smb:
                urls.smb = f"\\\\{host}\\{p.name}"
            if p.lpd and lpd_port:
                urls.lpd = f"lpd://{host}{'' if lpd_port == 515 else f':{lpd_port}'}/{p.name}"
            if p.raw_port:
                urls.raw = f"socket://{host}:{p.raw_port}"
        st = states.get(p.name, {})
        sides = st.get("sides-supported")
        out.append(
            PrinterOut(
                name=p.name,
                info=p.info or p.name,
                location=p.location,
                state=str(st.get("state") or "unknown"),
                state_message=str(st.get("printer-state-message") or ""),
                jobs=int(st.get("queued-job-count") or 0),
                needs_login=config.needs_login(p),
                may_print=allowed,
                default=p.default,
                color=bool(st["color-supported"]) if "color-supported" in st else None,
                duplex=(
                    any(str(s).startswith("two-sided") for s in sides)
                    if isinstance(sides, list)
                    else None
                ),
                urls=urls,
            )
        )
    return PrintersOut(
        host=host, running=serve.STATUS.running, cups=serve.STATUS.cups, printers=out
    )


class JobOut(BaseModel):
    id: int
    name: str
    printer: str
    state: str
    user: str
    created: datetime | None = None
    size_kb: int = 0
    pages: int = 0
    mine: bool


def _job(j: dict[str, Any], who: config.Who) -> JobOut:
    created = j.get("time-at-creation")
    return JobOut(
        id=int(j.get("job-id") or 0),
        name=str(j.get("job-name") or ""),
        printer=str(j.get("printer") or ""),
        state=str(j.get("state") or ""),
        user=str(j.get("job-originating-user-name") or ""),
        created=datetime.fromtimestamp(created, UTC) if isinstance(created, int) else None,
        size_kb=int(j.get("job-k-octets") or 0),
        pages=int(j.get("job-impressions-completed") or 0),
        mine=str(j.get("job-originating-user-name") or "") == who.ident,
    )


@router.get("/jobs", response_model=list[JobOut])
async def jobs(user: CurrentUser, session: Session, done: bool = False, all: bool = False):
    run = _running()
    who = await config.who_of(session, user)
    which = "completed" if done else "not-completed"
    try:
        found = await run.cups.jobs(
            which, user=None if (all and who.admin) else who.ident, limit=100
        )
    except CupsError as e:
        raise _cups_error(e) from e
    return [_job(j, who) for j in sorted(found, key=lambda j: -int(j.get("job-id") or 0))]


@router.delete("/jobs/{job_id}", status_code=204)
async def cancel(job_id: int, user: CurrentUser, session: Session):
    run = _running()
    who = await config.who_of(session, user)
    found = await run.cups.job_owner(job_id)
    if found is None:
        raise fail(404, "job_not_found", "Deze opdracht bestaat niet (meer)")
    if found[0] != who.ident and not who.admin:
        raise fail(403, "job_not_yours", "Dit is niet jouw opdracht")
    try:
        await run.cups.cancel(job_id)
    except CupsError as e:
        raise _cups_error(e) from e


class PrintIn(BaseModel):
    node_id: uuid.UUID
    printer: str
    copies: int = Field(1, ge=1, le=99)
    sides: str | None = None
    color: str | None = None
    pages: str = Field("", max_length=100)
    media: str | None = None


class PrintOut(BaseModel):
    job: int


@router.post("/print", response_model=PrintOut)
async def print_file(
    body: PrintIn, user: CurrentUser, session: Session, settings: Conf, request: Request
):
    """Een bestand uit Bestanden: PDF, afbeeldingen, tekst of PostScript."""
    run = _running()
    who = await config.who_of(session, user, client_ip(request))
    conf = await config.load(session)
    p = conf.by_name(body.printer)
    if p is None or not config.may_print(p, who):
        raise fail(404, "printer_not_found", "Deze printer bestaat niet of je mag er niet op")
    node = (await get_tree_access(session, user, body.node_id, "read")).node
    if node.kind != "file" or not node.blob_id:
        raise fail(422, "not_a_file", "Alleen een bestand kan geprint worden")
    mime = (node.mime or "application/octet-stream").split(";")[0].strip()
    if mime not in PRINTABLE:
        raise fail(
            422,
            "not_printable",
            "Dit soort bestand kan de printer niet lezen; zet het eerst om naar PDF "
            "(rechtsklik → Omzetten)",
            mime=mime,
        )
    path = Path(BlobStore(settings.blob_dir).path(node.blob_id))

    async def data():
        async with await anyio.open_file(path, "rb") as f:
            while chunk := await f.read(256 * 1024):
                yield chunk

    options: dict[str, Any] = {"copies": body.copies, "page-ranges": body.pages}
    if body.sides in config.SIDES:
        options["sides"] = body.sides
    if body.color in ("color", "monochrome"):
        options["print-color-mode"] = body.color
    if body.media in config.MEDIA:
        options["media"] = body.media
    try:
        job = await run.cups.print_job(
            p.name, data(), user=who.ident, title=node.name, fmt=mime, options=options
        )
    except CupsError as e:
        raise _cups_error(e) from e
    return PrintOut(job=job)


# -- beheer ----------------------------------------------------------------------------------------


class Named(BaseModel):
    id: uuid.UUID
    name: str
    email: str = ""


class StatusOut(BaseModel):
    running: bool
    cups: bool
    cups_error: str
    listening: dict[str, int]
    listen_errors: dict[str, str]
    printer_errors: dict[str, str]
    reconciled_at: float
    socket: str
    host: str
    tls: bool


class AdminOut(BaseModel):
    printers: list[dict[str, Any]]
    status: StatusOut
    users: list[Named]
    groups: list[Named]


@admin.get("", response_model=AdminOut)
async def overview(user: AdminUser, session: Session, settings: Conf, request: Request):
    conf = await config.load(session)
    users = await session.scalars(
        select(User).where(User.disabled_at.is_(None)).order_by(User.display_name)
    )
    groups = await session.scalars(select(Group).order_by(Group.name))
    run = serve.RUNNING
    st = serve.STATUS
    return AdminOut(
        printers=[config.public(p) for p in conf.printers],
        status=StatusOut(
            running=st.running,
            cups=st.cups,
            cups_error=st.cups_error,
            listening=dict(st.listening),
            listen_errors=dict(st.listen_errors),
            printer_errors=dict(st.printer_errors),
            reconciled_at=st.reconciled_at,
            socket=str(run.cups.socket) if run else "",
            host=_host(settings, request),
            tls=st.tls,
        ),
        users=[
            Named(id=u.id, name=u.display_name or u.email, email=u.email)
            for u in users
            if u.role != "guest"
        ],
        groups=[Named(id=g.id, name=g.name) for g in groups],
    )


@admin.put("/printers/{name}", response_model=dict)
async def put_printer(
    name: str, body: config.Printer, user: AdminUser, session: Session, settings: Conf
):
    """Toevoegen (nieuwe naam) of wijzigen; een andere naam in de body = hernoemen."""
    conf = await config.load(session)
    old = conf.by_name(name)
    printers = [p for p in conf.printers if p is not old]
    if body.default:
        for p in printers:
            p.default = False
    if (
        body.driver.startswith("upload:")
        and not (serve.ppd_dir(settings) / f"{body.driver[7:]}.ppd").exists()
    ):
        raise fail(422, "ppd_missing", "Upload de PPD eerst")
    if old is not None:
        printers.insert(conf.printers.index(old), body)
    else:
        printers.append(body)
    new = config.Config(printers=printers)
    problem = config.check(new)
    if problem:
        raise fail(422, "printer_invalid", problem)
    await config.save(session, new)
    serve.poke()
    return config.public(body)


@admin.delete("/printers/{name}", status_code=204)
async def delete_printer(name: str, user: AdminUser, session: Session):
    conf = await config.load(session)
    old = conf.by_name(name)
    if old is None:
        raise fail(404, "printer_not_found", "Deze printer bestaat niet")
    await config.save(session, config.Config(printers=[p for p in conf.printers if p is not old]))
    serve.poke()


@admin.post("/printers/{name}/test", response_model=PrintOut)
async def test_page(name: str, user: AdminUser, session: Session):
    run = _running()
    p = (await config.load(session)).by_name(name)
    if p is None:
        raise fail(404, "printer_not_found", "Deze printer bestaat niet")
    now = datetime.now().astimezone().strftime("%d-%m-%Y %H:%M")
    lines = [
        f"Printer: {p.info or p.name} ({p.name})",
        f"Locatie: {p.location or '-'}",
        f"Apparaat: {p.uri}",
        f"Driver: {p.driver}",
        f"Geprint op {now} door {user.email}",
        "",
        "Zie je vier grijze vlakken en een kader rond de pagina, dan werkt de printer.",
    ]
    try:
        job = await run.cups.print_job(
            p.name,
            testpage.pdf("Testpagina", lines),
            user=user.email,
            title="Testpagina",
            fmt="application/pdf",
        )
    except CupsError as e:
        raise _cups_error(e) from e
    return PrintOut(job=job)


class DriverOut(BaseModel):
    driver: str
    make: str
    model: str
    lang: str = ""


@admin.get("/drivers", response_model=list[DriverOut])
async def drivers(user: AdminUser, q: str = "", limit: int = 100):
    run = _running()
    try:
        found = await run.cups.ppds()
    except CupsError as e:
        raise _cups_error(e) from e
    words = [w for w in q.lower().split() if w]
    out = []
    for d in found:
        text = f"{d['make']} {d['model']}".lower()
        if all(w in text for w in words):
            out.append(
                DriverOut(
                    driver=f"ppd:{d['name']}", make=d["make"], model=d["model"], lang=d["lang"]
                )
            )
            if len(out) >= max(1, min(limit, 500)):
                break
    return out


@admin.post("/ppd", response_model=DriverOut)
async def upload_ppd(user: AdminUser, settings: Conf, file: Annotated[UploadFile, File()]):
    raw = await file.read(PPD_MAX + 1)
    if len(raw) > PPD_MAX:
        raise fail(413, "ppd_too_big", "Een PPD is hoogstens 4 MB")
    if raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            raise fail(422, "ppd_invalid", "Dit is geen PPD-bestand") from None
    if not raw.lstrip().startswith(b"*PPD-Adobe:"):
        raise fail(422, "ppd_invalid", "Dit is geen PPD-bestand (*PPD-Adobe ontbreekt)")
    model = ""
    for line in raw.decode("latin-1").splitlines():
        if line.startswith("*ModelName:") or line.startswith("*NickName:"):
            model = line.split(":", 1)[1].strip().strip('"')
            if line.startswith("*NickName:"):
                break
    sha = hashlib.sha256(raw).hexdigest()
    folder = serve.ppd_dir(settings)
    await anyio.Path(folder).mkdir(parents=True, exist_ok=True)
    await anyio.Path(folder / f"{sha}.ppd").write_bytes(raw)
    return DriverOut(driver=f"upload:{sha}", make="Eigen PPD", model=model or file.filename or "")


class Found(BaseModel):
    name: str
    uri: str
    make: str = ""
    driverless: bool = False
    kind: str = ""


@admin.post("/discover", response_model=list[Found])
async def discover(user: AdminUser):
    """De aankondiger in de container zoekt 3 s via mDNS (IPP, IPPS, LPD, raw 9100)."""
    run = _running()
    folder = serve.platform_dir(run.folder)
    asked = time.time()
    try:
        await anyio.Path(folder).mkdir(parents=True, exist_ok=True)
        await anyio.Path(folder / "browse.request").write_text(str(asked))
    except OSError as e:
        raise fail(503, "printserver_folder", f"De gedeelde map is niet schrijfbaar ({e})") from e
    result = anyio.Path(folder / "discovered.json")
    end = time.monotonic() + DISCOVER_S
    while time.monotonic() < end:
        try:
            if (await result.stat()).st_mtime >= asked:
                break
        except OSError:
            pass
        await asyncio.sleep(0.3)
    else:
        raise fail(
            504,
            "discover_timeout",
            "Geen antwoord van de container printserver (zoeken in het netwerk)",
        )
    try:
        items = json.loads(await result.read_text())
    except (OSError, ValueError):
        items = []
    out = []
    for item in items if isinstance(items, list) else []:
        try:
            out.append(Found.model_validate(item))
        except ValueError:
            continue
    return out


class ProbeIn(BaseModel):
    uri: str = Field(max_length=1024)


class ProbeOut(BaseModel):
    reachable: bool
    make: str = ""
    driverless: bool = False
    formats: list[str] = []
    message: str = ""


@admin.post("/probe", response_model=ProbeOut)
async def probe(body: ProbeIn, user: AdminUser):
    """Is het apparaat bereikbaar, en kan het zonder driver (IPP Everywhere of AirPrint)?"""
    try:
        parts = urlsplit(body.uri.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        raise fail(422, "uri_invalid", "Dit adres klopt niet") from None
    if not host:
        raise fail(422, "uri_invalid", "Dit adres klopt niet")
    scheme = parts.scheme.lower()
    if scheme in ("ipp", "ipps", "http", "https"):
        secure = scheme in ("ipps", "https")
        url = f"{'https' if secure else 'http'}://{parts.netloc}{parts.path or '/ipp/print'}"
        if port is None:
            url = f"{'https' if secure else 'http'}://{host}:631{parts.path or '/ipp/print'}"
        msg = ipp.request(
            ipp.GET_PRINTER_ATTRIBUTES,
            attrs=[
                ("printer-uri", [ipp.uri(body.uri.strip())]),
                (
                    "requested-attributes",
                    [
                        ipp.keyword(a)
                        for a in (
                            "printer-make-and-model",
                            "document-format-supported",
                            "printer-state",
                        )
                    ],
                ),
            ],
        )
        try:
            async with httpx.AsyncClient(verify=False, timeout=6.0) as client:  # noqa: S501
                res = await client.post(
                    url, content=msg.encode(), headers={"Content-Type": "application/ipp"}
                )
            answer, _ = ipp.parse(res.content)
        except (httpx.HTTPError, ipp.Incomplete, ipp.Malformed) as e:
            return ProbeOut(
                reachable=False, message=f"Geen IPP op dit adres ({e.__class__.__name__})"
            )
        g = answer.group(ipp.PRINTER)
        make = g.get("printer-make-and-model") if g else None
        formats_attr = g.get("document-format-supported") if g else None
        formats = formats_attr.texts() if formats_attr else []
        driverless = any(f in formats for f in ("image/pwg-raster", "image/urf", "application/pdf"))
        return ProbeOut(
            reachable=True,
            make=make.text() if make else "",
            driverless=driverless,
            formats=formats[:20],
            message="" if driverless else "Geen IPP Everywhere: kies een driver",
        )
    default_port = {"socket": 9100, "lpd": 515, "smb": 445}.get(scheme)
    if default_port is None:
        return ProbeOut(reachable=False, message="Dit soort adres kan niet nagekeken worden")
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port or default_port), 4)
        writer.close()
    except (OSError, TimeoutError):
        return ProbeOut(reachable=False, message=f"Niets op poort {port or default_port}")
    return ProbeOut(reachable=True, message="Bereikbaar; kies een driver voor deze printer")


@admin.post("/apply", status_code=204)
async def apply(user: AdminUser):
    """Alles opnieuw in CUPS zetten (bv. na het vervangen van de container)."""
    run = _running()
    path = serve.platform_dir(run.folder) / "applied.json"
    await anyio.Path(path).unlink(missing_ok=True)
    serve.poke()
