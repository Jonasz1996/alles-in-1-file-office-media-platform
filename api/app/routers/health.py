"""Gezondheid met details en metrics voor ClusterForge en Zabbix (BACKLOG.md punt 4).

`/health` zegt alleen dat het proces draait. Deze twee zeggen hoe het ervoor staat:

GET /health/details   JSON: status (ok | degraded | down), versie, node, modus, en per onderdeel
                      de stand: database (met de tijd van SELECT 1 en de migratie), opslag
                      (schrijfbaar, vrije ruimte), mediaworker. 200 bij ok en degraded, 503 bij
                      down, zodat een check van ClusterForge alleen op de statuscode kan letten.
GET /metrics          Dezelfde metingen als Prometheus-tekst (text/plain; version=0.0.4), plus
                      tellers: gebruikers, bestanden, gebruikte opslag, en de zware tools (nu
                      bezig, gestart per soort, geweigerd met 429).

Allebei alleen met `Authorization: Bearer <PLATFORM_HEALTH_TOKEN>` (uit de .env). Zonder token in
de .env bestaan ze niet (404): niemand kan dan aftasten wat er draait. Geen geheimen of namen van
gebruikers in een antwoord; fouten alleen als soort (de naam van de exceptie).
"""

from __future__ import annotations

import asyncio
import hmac
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func, select, text

from app import __version__, errors
from app.config import Settings, get_settings
from app.db import Session
from app.models import Blob, Node, User

router = APIRouter(tags=["systeem"])
Config = Annotated[Settings, Depends(get_settings)]

# Onder deze vrije ruimte (deel van het geheel) is de opslag "degraded"
DISK_LOW = 0.05
WORKER_TIMEOUT_S = 3.0


def _check_token(request: Request, settings: Settings) -> None:
    token = settings.health_token
    if not token:
        raise errors.fail(404, "not_found", "Niet gevonden")
    given = request.headers.get("authorization", "")
    scheme, _, value = given.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(value.strip(), token):
        raise errors.fail(401, "not_logged_in", "Token ontbreekt of klopt niet")


@dataclass
class Check:
    state: str  # ok | degraded | down | off
    info: dict[str, Any] = field(default_factory=dict)


async def _database(session) -> Check:
    start = time.perf_counter()
    try:
        await session.execute(text("SELECT 1"))
        latency = time.perf_counter() - start
        revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
    except Exception as e:  # noqa: BLE001 - elke fout is hier "down", met alleen de soort
        return Check("down", {"error": type(e).__name__})
    from app.migrate import head_revision

    head = head_revision()
    state = "ok" if revision == head else "degraded"
    return Check(state, {"latency_s": round(latency, 4), "revision": revision, "head": head})


def _storage(settings: Settings) -> Check:
    path = settings.blob_dir
    try:
        path.mkdir(parents=True, exist_ok=True)
        # Schrijfbaar? Eén klein bestand, meteen weer weg (de mount van het cluster kan hangen of
        # alleen-lezen zijn)
        fd, name = tempfile.mkstemp(dir=path, prefix=".health-")
        os.close(fd)
        os.unlink(name)
        usage = shutil.disk_usage(path)
    except OSError as e:
        return Check("down", {"error": type(e).__name__})
    free = usage.free / usage.total if usage.total else 0.0
    state = "degraded" if free < DISK_LOW else "ok"
    return Check(state, {"free_bytes": usage.free, "total_bytes": usage.total})


async def _worker(settings: Settings) -> Check:
    if not settings.media_enabled:
        return Check("off")
    from app.media import client

    try:
        caps = await client.caps(limit_s=WORKER_TIMEOUT_S)
    except (client.WorkerBusy, TimeoutError):
        return Check("degraded", {"error": "busy"})
    except Exception as e:  # noqa: BLE001 - weg, of een antwoord dat niet klopt
        return Check("degraded", {"error": type(e).__name__})
    return Check("ok", {"ocr": bool(getattr(caps, "ocr", False))})


async def details(session, settings: Settings) -> tuple[str, dict[str, Check]]:
    try:
        storage = await asyncio.wait_for(asyncio.to_thread(_storage, settings), 10)
    except TimeoutError:
        storage = Check("down", {"error": "timeout"})
    checks = {
        "database": await _database(session),
        "storage": storage,
        "media_worker": await _worker(settings),
    }
    # De database en de opslag zijn nodig; de worker niet (zonder hem werkt Bestanden gewoon)
    if any(checks[k].state == "down" for k in ("database", "storage")):
        status = "down"
    elif any(c.state in ("degraded", "down") for c in checks.values()):
        status = "degraded"
    else:
        status = "ok"
    return status, checks


@router.get("/health/details")
async def health_details(request: Request, session: Session, settings: Config) -> JSONResponse:
    _check_token(request, settings)
    status, checks = await details(session, settings)
    body = {
        "status": status,
        "version": __version__,
        "node": settings.node_name,
        "mode": settings.mode,
        "checks": {k: {"state": c.state, **c.info} for k, c in checks.items()},
    }
    return JSONResponse(
        body, status_code=503 if status == "down" else 200, headers={"Cache-Control": "no-store"}
    )


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


@router.get("/metrics")
async def metrics(request: Request, session: Session, settings: Config) -> PlainTextResponse:
    _check_token(request, settings)
    status, checks = await details(session, settings)
    lines: list[str] = []

    def metric(name: str, kind: str, help_: str, value: float, labels: str = "") -> None:
        lines.append(f"# HELP platform_{name} {help_}")
        lines.append(f"# TYPE platform_{name} {kind}")
        lines.append(f"platform_{name}{labels} {value}")

    up = {"ok": 1, "degraded": 1, "down": 0, "off": 0}
    version, node = _label(__version__), _label(settings.node_name)
    info = f'{{version="{version}",node="{node}",mode="{settings.mode}"}}'
    metric("info", "gauge", "Versie, node en modus van het platform.", 1, info)
    metric("up", "gauge", "1 als het platform werkt (ok of degraded).", up[status])
    metric("degraded", "gauge", "1 als een onderdeel niet helemaal goed is.", int(status != "ok"))
    db = checks["database"]
    metric("database_up", "gauge", "1 als SELECT 1 lukt.", up[db.state])
    if "latency_s" in db.info:
        metric("database_latency_seconds", "gauge", "Duur van SELECT 1.", db.info["latency_s"])
        metric(
            "database_migration_current",
            "gauge",
            "1 als de database op de laatste migratie staat.",
            int(db.info["revision"] == db.info["head"]),
        )
    st = checks["storage"]
    metric("storage_writable", "gauge", "1 als de blobmap schrijfbaar is.", up[st.state])
    if "free_bytes" in st.info:
        metric("storage_free_bytes", "gauge", "Vrije ruimte bij de blobs.", st.info["free_bytes"])
        metric("storage_total_bytes", "gauge", "Grootte van de schijf.", st.info["total_bytes"])
    wk = checks["media_worker"]
    metric(
        "media_worker_up",
        "gauge",
        "1 als de mediaworker antwoordt (0 als hij uit staat).",
        int(wk.state == "ok"),
    )
    # Zware tools (pdf_tools.SLOTS): wat er nu loopt, en sinds de start van dit proces
    from app.toolslots import SLOTS

    metric("tools_running", "gauge", "Zware tools die nu lopen.", sum(SLOTS.users.values()))
    metric("tools_slots_total", "gauge", "Grens: zware tools tegelijk op de server.", SLOTS.total)
    metric(
        "tools_slots_per_user",
        "gauge",
        "Grens: zware tools tegelijk per gebruiker.",
        SLOTS.per_user,
    )
    lines.append("# HELP platform_tools_runs_total Gestarte zware tools per soort, sinds de start.")
    lines.append("# TYPE platform_tools_runs_total counter")
    for kind in sorted(SLOTS.runs):
        lines.append(f'platform_tools_runs_total{{kind="{_label(kind)}"}} {SLOTS.runs[kind]}')
    lines.append(
        "# HELP platform_tools_seconds Hoe lang zware tools duurden per soort, sinds de start."
    )
    lines.append("# TYPE platform_tools_seconds histogram")
    for kind in sorted(SLOTS.seconds):
        counts, total, n = SLOTS.seconds[kind]
        label = _label(kind)
        running = 0
        for edge, c in zip(SLOTS.BUCKETS, counts, strict=True):
            running += c
            lines.append(f'platform_tools_seconds_bucket{{kind="{label}",le="{edge:g}"}} {running}')
        lines.append(f'platform_tools_seconds_bucket{{kind="{label}",le="+Inf"}} {n}')
        lines.append(f'platform_tools_seconds_sum{{kind="{label}"}} {total:.3f}')
        lines.append(f'platform_tools_seconds_count{{kind="{label}"}} {n}')
    metric(
        "tools_refused_total",
        "counter",
        "Hoe vaak een zware tool 429 (te druk) gaf, sinds de start.",
        SLOTS.refused,
    )
    lines.append(
        "# HELP platform_tools_refused_by_kind_total Geweigerd (429) per soort, sinds de start."
    )
    lines.append("# TYPE platform_tools_refused_by_kind_total counter")
    for kind in sorted(SLOTS.refused_kind):
        n = SLOTS.refused_kind[kind]
        lines.append(f'platform_tools_refused_by_kind_total{{kind="{_label(kind)}"}} {n}')
    lines.append(
        "# HELP platform_tools_errors_total Mislukte zware tools per soort en foutcode (crash en"
        " timeout: de werker viel of duurde te lang), sinds de start."
    )
    lines.append("# TYPE platform_tools_errors_total counter")
    for (kind, code), n in sorted(SLOTS.failed.items()):
        lines.append(
            f'platform_tools_errors_total{{kind="{_label(kind)}",code="{_label(code)}"}} {n}'
        )
    lines.append(
        "# HELP platform_tools_pdf_op_seconds Duur van de PDF-bewerkingen per bewerking (som en"
        " aantal), sinds de start."
    )
    lines.append("# TYPE platform_tools_pdf_op_seconds summary")
    for op, (total, n) in sorted(SLOTS.op_seconds.items()):
        lines.append(f'platform_tools_pdf_op_seconds_sum{{op="{_label(op)}"}} {total:.3f}')
        lines.append(f'platform_tools_pdf_op_seconds_count{{op="{_label(op)}"}} {n}')
    _translate_metrics(lines)
    _convert_metrics(lines)
    if db.state != "down":
        users = await session.scalar(select(func.count()).select_from(User)) or 0
        nodes = await session.scalar(
            select(func.count()).select_from(Node).where(Node.kind == "file")
        )
        used = await session.scalar(select(func.coalesce(func.sum(Blob.size), 0))) or 0
        metric("users", "gauge", "Aantal accounts.", users)
        metric("files", "gauge", "Aantal bestanden (ook in de prullenbak).", nodes or 0)
        metric("blob_bytes", "gauge", "Grootte van alle unieke inhoud samen.", used)
    return PlainTextResponse(
        "\n".join(lines) + "\n",
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


def _translate_metrics(lines: list[str]) -> None:
    """Vertalen (backlog-tools punt 118): verzoeken, tekens en fouten per soort (text of file)."""
    from app.translate.engine import STATS

    lines.append(
        "# HELP platform_tools_translate_total Gelukte vertalingen per soort, sinds de start."
    )
    lines.append("# TYPE platform_tools_translate_total counter")
    for kind, n in sorted(STATS.requests.items()):
        lines.append(f'platform_tools_translate_total{{kind="{_label(kind)}"}} {n}')
    lines.append(
        "# HELP platform_tools_translate_chars_total Vertaalde tekens per soort, sinds de start."
    )
    lines.append("# TYPE platform_tools_translate_chars_total counter")
    for kind, n in sorted(STATS.chars.items()):
        lines.append(f'platform_tools_translate_chars_total{{kind="{_label(kind)}"}} {n}')
    lines.append(
        "# HELP platform_tools_translate_errors_total Mislukte vertalingen per soort en foutcode,"
        " sinds de start."
    )
    lines.append("# TYPE platform_tools_translate_errors_total counter")
    for (kind, code), n in sorted(STATS.failed.items()):
        labels = f'kind="{_label(kind)}",code="{_label(code)}"'
        lines.append(f"platform_tools_translate_errors_total{{{labels}}} {n}")


def _convert_metrics(lines: list[str]) -> None:
    """Afbeeldingen omzetten per doelformaat (backlog-tools punt 137)."""
    # Alleen als de plugin tools geladen is (docs/plugins.md: uit = niet geïmporteerd)
    convert = sys.modules.get("app.routers.convert_tools")
    FORMATS_DONE = convert.FORMATS_DONE if convert is not None else {}

    lines.append(
        "# HELP platform_tools_convert_total Gelukte omzettingen per doelformaat, sinds de start."
    )
    lines.append("# TYPE platform_tools_convert_total counter")
    for fmt, n in sorted(FORMATS_DONE.items()):
        lines.append(f'platform_tools_convert_total{{format="{_label(fmt)}"}} {n}')
