"""Virusscan (plugin `virusscan`, standaard uit): nieuwe bestanden op de achtergrond laten
nakijken door ClamAV (clamd, een eigen container: infra/single/compose.virusscan.yaml).

Niets hiervan zit in het uploadpad (richtlijn 5): een upload is klaar zoals altijd, en deze
lus loopt erachteraan. Elke ronde (één node tegelijk, app.singleton) neemt hij de volgende
blobs op volgorde van created_at, stuurt hun inhoud via het INSTREAM-protocol naar clamd en
schuift de cursor op. Blob = inhoud: dezelfde inhoud wordt maar één keer gescand.

Gevonden: elk bestand met die inhoud gaat naar de prullenbak van de eigenaar (optie
"quarantaine", standaard aan; terugzetten kan, de beheerder beslist) en de eigenaar en alle
beheerders krijgen een melding "virus". De stand (cursor, tellingen, de laatste vondsten,
of clamd bereikbaar is) staat in de setting "virusscan"; GET /api/v1/admin/virusscan toont hem.
De uitslag per inhoud (schoon, besmet, te groot, fout) staat in virus_result (0044): Bestanden
toont hem per bestand, en scan_now() scant één inhoud op aanvraag (rechtsklik, Virusscan).

Is clamd niet bereikbaar, dan blijft de cursor staan en probeert de volgende ronde opnieuw:
er wordt niets overgeslagen. Inhoud groter dan de optie max_mb wordt niet gescand (geteld als
"te groot"). Bij de eerste keer aanzetten begint de cursor bij nu, tenzij de optie "bestaande"
aan staat: dan wordt alles van vroeger ook nagekeken.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import notify, plugins, singleton
from app.config import Settings
from app.db import get_engine
from app.models import Blob, Node, Setting, User, VirusResult
from app.storage import BlobStore

log = logging.getLogger("platform.virusscan")

PLUGIN = "virusscan"
KEY = "virusscan"
EVERY_S = 30.0
BATCH = 25
CHUNK = 1 << 16
KEEP_FOUND = 200
TIMEOUT_S = 120.0


class ClamdError(Exception):
    """clamd is er niet of antwoordt niet zoals verwacht."""


def _opts(state: dict[str, dict[str, Any]]) -> dict[str, Any]:
    o = plugins.options_of(state, PLUGIN)
    try:
        port = int(o.get("port") or 3310)
    except (TypeError, ValueError):
        port = 3310
    try:
        max_mb = max(1, int(o.get("max_mb") or 100))
    except (TypeError, ValueError):
        max_mb = 100
    return {
        "host": str(o.get("host") or "clamav").strip(),
        "port": port,
        "max_bytes": max_mb * 1024 * 1024,
        "quarantine": bool(o.get("quarantine", True)),
        "existing": bool(o.get("existing", False)),
    }


async def _talk(host: str, port: int, command: bytes, path: Path | None = None) -> str:
    """Eén opdracht aan clamd (z-variant: antwoord eindigt op NUL). Met path: INSTREAM."""
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 10)
    except (OSError, TimeoutError) as exc:
        # Zonder taal (de oorzaak komt in een Nederlandse én een Engelse zin): adres en fout.
        # "Name or service not known" = er draait geen container clamav (VIRUSSCAN niet aan).
        raise ClamdError(f"{host}:{port}: {exc or type(exc).__name__}") from exc
    try:
        writer.write(b"z" + command + b"\0")
        if path is not None:
            with path.open("rb") as f:
                while chunk := await asyncio.to_thread(f.read, CHUNK):
                    writer.write(struct.pack("!L", len(chunk)) + chunk)
                    await writer.drain()
            writer.write(struct.pack("!L", 0))
        await writer.drain()
        answer = await asyncio.wait_for(reader.readuntil(b"\0"), TIMEOUT_S)
    except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as e:
        raise ClamdError(f"{host}:{port}: {type(e).__name__}") from e
    finally:
        writer.close()
    return answer.rstrip(b"\0").decode("utf-8", "replace").strip()


async def ping(host: str, port: int) -> bool:
    try:
        return await _talk(host, port, b"PING") == "PONG"
    except ClamdError:
        return False


async def scan_file(host: str, port: int, path: Path) -> str | None:
    """None = schoon, anders de naam van wat clamd vond. ClamdError bij een fout."""
    answer = await _talk(host, port, b"INSTREAM", path)
    # "stream: OK", "stream: Eicar-Test-Signature FOUND", "INSTREAM size limit exceeded. ERROR"
    if answer.endswith(" OK"):
        return None
    if answer.endswith(" FOUND"):
        return answer.removeprefix("stream:").removesuffix("FOUND").strip() or "onbekend"
    raise ClamdError(answer[:200])


async def _state(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def _save(session: AsyncSession, value: dict[str, Any]) -> None:
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value=value))
    else:
        row.value = dict(value)
    await session.commit()


async def _found(
    session: AsyncSession, sha: str, signature: str, quarantine: bool
) -> list[dict[str, str]]:
    """Wat er met een besmette inhoud gebeurt: bestanden naar de prullenbak, meldingen."""
    from app.routers import files as files_router

    nodes = (
        await session.scalars(
            select(Node).where(Node.blob_id == sha, Node.kind == "file", Node.deleted_at.is_(None))
        )
    ).all()
    out = [{"id": str(n.id), "name": n.name, "owner": str(n.owner_id)} for n in nodes]
    if quarantine and nodes:
        now = datetime.now(UTC)
        for n in nodes:
            n.deleted_at = now
        await session.commit()
        for n in nodes:
            try:
                await files_router.notify(session, n, "node.deleted")
            except Exception:  # noqa: BLE001 - de boom bijwerken is een extraatje
                log.exception("virusscan: melding aan open apps mislukt")
    admins = (
        await session.scalars(
            select(User.id).where(User.role == "admin", User.disabled_at.is_(None))
        )
    ).all()
    for n in nodes or [None]:
        to = set(admins) | ({n.owner_id} if n is not None else set())
        params = {"name": n.name if n else sha[:12], "virus": signature, "moved": quarantine}
        await notify.add(session, to, "virus", params, "/prullenbak" if quarantine else None)
    return out


async def record(
    session: AsyncSession, sha: str, status: str, signature: str | None = None
) -> None:
    """De uitslag van een inhoud bewaren (de vorige vervangen); commit."""
    row = await session.get(VirusResult, sha)
    if row is None:
        session.add(VirusResult(blob_sha=sha, status=status, signature=signature))
    else:
        row.status, row.signature, row.scanned_at = status, signature, datetime.now(UTC)
    await session.commit()


async def scan_now(session: AsyncSession, settings: Settings, sha: str, size: int) -> VirusResult:
    """Eén inhoud nu scannen (op aanvraag). Besmet: zoals in de ronde (prullenbak, meldingen).
    ClamdError als clamd niet bereikbaar is."""
    opts = _opts(await plugins.read(session))
    await session.commit()  # niets openhouden tijdens het scannen
    if size > opts["max_bytes"]:
        await record(session, sha, "te_groot")
    else:
        path = BlobStore(settings.blob_dir).path(sha)
        try:
            signature = await scan_file(opts["host"], opts["port"], path)
        except ClamdError:
            if not await ping(opts["host"], opts["port"]):
                raise
            await record(session, sha, "fout")
        else:
            if signature:
                log.warning("virusscan (op aanvraag): %s in blob %s", signature, sha)
                await record(session, sha, "besmet", signature[:200])
                await _found(session, sha, signature, opts["quarantine"])
            else:
                await record(session, sha, "schoon")
    row = await session.get(VirusResult, sha, populate_existing=True)
    assert row is not None
    return row


async def run_once(settings: Settings) -> int:
    """Eén ronde; geeft hoeveel inhoud er gescand is."""
    async with singleton.once(settings, "virusscan") as mine:
        if not mine:
            return 0
        maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
        async with maker() as session:
            return await _round(session, settings)


async def _round(session: AsyncSession, settings: Settings) -> int:
    opts = _opts(await plugins.read(session))
    st = await _state(session)
    if "cursor" not in st:
        st["cursor"] = (
            ["1970-01-01T00:00:00+00:00", ""]
            if opts["existing"]
            else [
                datetime.now(UTC).isoformat(),
                "",
            ]
        )
    at, last = datetime.fromisoformat(st["cursor"][0]), st["cursor"][1]
    rows = (
        await session.execute(
            select(Blob.sha256, Blob.size, Blob.created_at)
            .where(or_(Blob.created_at > at, (Blob.created_at == at) & (Blob.sha256 > last)))
            .order_by(Blob.created_at, Blob.sha256)
            .limit(BATCH)
        )
    ).all()
    await session.commit()
    if not rows:
        st["clamd"] = "ok" if await ping(opts["host"], opts["port"]) else "onbereikbaar"
        await _save(session, st)
        return 0
    blobs = BlobStore(settings.blob_dir)
    done = 0
    for sha, size, created in rows:
        try:
            if size > opts["max_bytes"]:
                st["too_big"] = int(st.get("too_big", 0)) + 1
                await record(session, sha, "te_groot")
            else:
                path = blobs.path(sha)
                if not path.exists():
                    st["missing"] = int(st.get("missing", 0)) + 1
                else:
                    signature = await scan_file(opts["host"], opts["port"], path)
                    st["scanned"] = int(st.get("scanned", 0)) + 1
                    await record(
                        session,
                        sha,
                        "besmet" if signature else "schoon",
                        (signature or "")[:200] or None,
                    )
                    if signature:
                        log.warning("virusscan: %s in blob %s", signature, sha)
                        files = await _found(session, sha, signature, opts["quarantine"])
                        found = list(st.get("found", []))
                        found.insert(
                            0,
                            {
                                "sha256": sha,
                                "signature": signature,
                                "at": datetime.now(UTC).isoformat(timespec="seconds"),
                                "files": files,
                                "quarantine": opts["quarantine"],
                            },
                        )
                        st["found"] = found[:KEEP_FOUND]
                        st["infected"] = int(st.get("infected", 0)) + 1
        except ClamdError as exc:
            if await ping(opts["host"], opts["port"]):
                # clamd leeft maar weigert deze inhoud (bv. groter dan zijn StreamMaxLength):
                # overslaan en tellen, anders blijft de cursor hier eeuwig staan
                log.warning("virusscan: blob %s niet gescand: %s", sha, exc)
                st["errors"] = int(st.get("errors", 0)) + 1
                await record(session, sha, "fout")
                st["cursor"] = [created.isoformat(), sha]
                await _save(session, st)
                done += 1
                continue
            st["clamd"] = "onbereikbaar"
            st["error"] = str(exc)[:300]
            await _save(session, st)
            log.warning("virusscan: %s", exc)
            return done
        st["cursor"] = [created.isoformat(), sha]
        st["clamd"], st["error"] = "ok", ""
        st["last_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        done += 1
        await _save(session, st)
    return done


async def loop(settings: Settings) -> None:
    """De taak van de plugin: scannen tot ze geannuleerd wordt (plugin uit)."""
    while True:
        try:
            n = await run_once(settings)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - één ronde mislukt: de volgende probeert opnieuw
            log.exception("virusscan: ronde mislukt")
            n = 0
        # Een volle ronde: meteen door; anders even wachten
        await asyncio.sleep(0.5 if n >= BATCH else EVERY_S)


async def status(session: AsyncSession) -> dict[str, Any]:
    st = await _state(session)
    return {
        "clamd": st.get("clamd", "onbekend"),
        "error": st.get("error", ""),
        "scanned": int(st.get("scanned", 0)),
        "infected": int(st.get("infected", 0)),
        "too_big": int(st.get("too_big", 0)),
        "errors": int(st.get("errors", 0)),
        "last_at": st.get("last_at"),
        "found": st.get("found", []),
    }
