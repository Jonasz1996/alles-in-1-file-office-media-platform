"""Overnemen uit FitTrackee (https://docs.fittrackee.org), via zijn API met je eigen e-mail en
wachtwoord, zodat FitTrackee daarna uit kan. Zoals "Overnemen uit wger" bij Workouts.

Wat er meekomt:

- **workouts** (`/api/workouts`, per 100, oudste eerst, en per workout `/api/workouts/<id>`):
  - met een bestand: het **originele bestand** (`/original/download`: GPX, TCX of FIT; een KML of
    KMZ, of een FitTrackee zonder die route: de GPX die FitTrackee maakt, `/gpx/download`). Sport
    rekent het zelf uit, zoals bij een import. Stond hetzelfde bestand er al (eerder als zip
    geïmporteerd), dan wordt die activiteit aangevuld in plaats van dubbel gemaakt;
  - zonder bestand (handmatig in FitTrackee): een activiteit zonder kaart met de cijfers van
    FitTrackee (datum, duur, bewegingstijd, afstand, stijgen en dalen, hartslag, calorieën);
  - de **titel**, de **sport** zoals jij hem in FitTrackee koos, de **beschrijving** en je
    **privénotitie** (samen in de notities), de **calorieën**, het **weer** (in meta) en de
    **uitrusting**;
  - de **foto's** (`media_attachments`, FitTrackee 1.3+): in Bestanden, map
    `Sport/FitTrackee/<datum> <titel>`, en gekoppeld aan de activiteit (meta "photos");
- **uitrusting** (`/api/equipments`, 0.8+): naam, soort, beschrijving, in gebruik en standaard
  per sport. Het totaal rekent Sport zelf uit de overgenomen workouts;
- de **sporten** (`/api/sports`): de namen van FitTrackee → de sporten van Sport.

Records en statistieken rekent Sport zelf uit de punten. Volgers, reacties en likes komen niet
mee (Sport is alleen voor jezelf).

Nog eens overnemen maakt niets dubbel: een activiteit onthoudt zijn workout (ext_id
"fittrackee:<id>"), uitrusting ook; wat je intussen in Sport wijzigde (naam, notities) blijft.

Aanmelden: FitTrackee 1.3.6+ geeft een cookie (`access_token_cookie`), oudere versies een
`auth_token` in het antwoord (Bearer). Het wachtwoord wordt niet bewaard en komt nooit in een
fout of log. Het overnemen loopt op de achtergrond (Job); de pagina vraagt de stand op.
"""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
import zlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import anyio
import anyio.to_thread
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import SportActivity, SportGear, User
from app.sport import gear as gear_mod
from app.sport import service, track
from app.sport.parse import MAX_BYTES, ParseError

log = logging.getLogger("platform.sport.fittrackee")

TIMEOUT = httpx.Timeout(120.0, connect=10.0)
PER_PAGE = 100
MAX_WORKOUTS = 50_000
MAX_PHOTO = 50 * 1024 * 1024
MAX_ERRORS = 100

# FitTrackee: soorten uitrusting → die van Sport (app/sport/gear.KINDS)
GEAR_KIND = {
    "shoe": "shoes",
    "shoes": "shoes",
    "bike": "bike",
    "bike trainer": "trainer",
    "kayak_boat": "boat",
    "kayak/boat": "boat",
    "skis": "skis",
    "snowshoes": "snowshoes",
    "racket": "racket",
    "board": "board",
    "paddle": "paddle",
    "skates": "skates",
}
FILE_FORMATS = ("gpx", "tcx", "fit")


class FtError(Exception):
    """Een vaste reden, nooit het wachtwoord."""


class NotThere(Exception):
    pass


def check_base(base: str) -> str:
    parts = urlsplit(base.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query:
        raise FtError("ongeldig adres van FitTrackee")
    out = base.strip().rstrip("/")
    if out.endswith("/api"):
        out = out[:-4]
    return out


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie."""
    return None


_COOKIE = re.compile(r"(?:^|;\s*|,\s*)access_token_cookie=([^;,\s]+)")


class Ft:
    def __init__(self, client: httpx.AsyncClient, base: str):
        self._client = client
        self.base = check_base(base)
        self._headers: dict[str, str] = {"Accept": "application/json"}

    def _take_cookie(self, resp: httpx.Response) -> None:
        # Zelf, zonder cookie-jar: die stuurt een Secure-cookie niet terug over http (FitTrackee
        # in het LAN zonder https)
        for value in resp.headers.get_list("set-cookie"):
            m = _COOKIE.search(value)
            if m and m.group(1) not in ('""', ""):
                self._headers["Cookie"] = f"access_token_cookie={m.group(1)}"

    async def _send(self, method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            resp = await self._client.request(
                method,
                self.base + path,
                headers={**self._headers, **kw.pop("headers", {})},
                timeout=TIMEOUT,
                follow_redirects=False,
                **kw,
            )
        except httpx.TimeoutException as exc:
            raise FtError("FitTrackee antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise FtError("FitTrackee is niet bereikbaar") from exc
        self._take_cookie(resp)
        return resp

    async def login(self, email: str, password: str) -> None:
        resp = await self._send(
            "POST", "/api/auth/login", json={"email": email, "password": password}
        )
        if resp.status_code == 404:
            raise FtError("geen FitTrackee op dit adres")
        if resp.status_code in (400, 401, 403):
            raise FtError("FitTrackee weigert het e-mailadres of wachtwoord")
        if resp.status_code == 429:
            raise FtError("FitTrackee: te veel pogingen, probeer het straks opnieuw")
        if resp.status_code >= 300:
            raise FtError(f"FitTrackee gaf HTTP {resp.status_code} bij het aanmelden")
        try:
            data = resp.json()
        except ValueError as exc:
            raise FtError("geen FitTrackee op dit adres (geen JSON)") from exc
        token = data.get("auth_token") if isinstance(data, dict) else None
        if isinstance(token, str) and token:
            self._headers["Authorization"] = f"Bearer {token}"
        elif "Cookie" not in self._headers:
            raise FtError("FitTrackee gaf geen sessie terug")

    async def get(self, path: str, **params: Any) -> dict[str, Any]:
        resp = await self._send("GET", path, params=params or None)
        if resp.status_code == 401:
            raise FtError("FitTrackee weigert de aanmelding (verlopen?)")
        if resp.status_code == 404:
            raise NotThere(path)
        if resp.status_code >= 300:
            raise FtError(f"FitTrackee gaf HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise FtError("geen FitTrackee op dit adres (geen JSON)") from exc
        if not isinstance(data, dict):
            raise FtError("onverwacht antwoord van FitTrackee")
        return data

    async def raw(self, path: str, limit: int) -> bytes | None:
        """Een bestand (None als het er niet is)."""
        try:
            async with self._client.stream(
                "GET", self.base + path, headers=self._headers, timeout=TIMEOUT
            ) as resp:
                self._take_cookie(resp)
                if resp.status_code in (404, 410, 500):
                    return None
                if resp.status_code >= 300:
                    raise FtError(f"FitTrackee gaf HTTP {resp.status_code} voor een bestand")
                out = bytearray()
                async for chunk in resp.aiter_bytes():
                    out += chunk
                    if len(out) > limit:
                        raise FtError("bestand te groot")
                return bytes(out)
        except httpx.TimeoutException as exc:
            raise FtError("FitTrackee antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise FtError("FitTrackee is niet bereikbaar") from exc


# --- omzetten -------------------------------------------------------------------------------


def parse_when(value: Any) -> datetime | None:
    """ "Mon, 01 Jan 2018 07:00:00 GMT" (Flask) of ISO 8601."""
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def parse_span(value: Any) -> float | None:
    """ "1:02:03", "0:45:00.500000" of "1 day, 2:00:00" (str van een timedelta) → seconden."""
    if not isinstance(value, str) or not value:
        return None
    days = 0
    m = re.match(r"^\s*(\d+) days?, (.*)$", value)
    if m:
        days, value = int(m.group(1)), m.group(2)
    parts = value.strip().split(":")
    try:
        if len(parts) != 3:
            return None
        h, mi, s = int(parts[0]), int(parts[1]), float(parts[2])
    except ValueError:
        return None
    return days * 86400 + h * 3600 + mi * 60 + s


def num(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def sport_of(label: str | None) -> str:
    return track.guess_sport(label) if label else "other"


def gear_kind(label: Any) -> str:
    return GEAR_KIND.get(str(label or "").strip().lower(), "other")


def notes_of(w: dict[str, Any]) -> str:
    parts = [str(w.get(k) or "").strip() for k in ("description", "notes")]
    return "\n\n".join(p for p in parts if p)[:10000]


def folder_name(text: str) -> str:
    name = re.sub(r"[\\/\x00-\x1f:*?\"<>|]+", " ", text).strip(" .")[:150].strip()
    return name or "Activiteit"


# --- de stand ---------------------------------------------------------------------------------


@dataclass
class Job:
    user_id: uuid.UUID
    state: str = "running"  # running | done | failed
    message: str = ""
    total: int = 0
    done: int = 0
    new: int = 0
    linked: int = 0
    updated: int = 0
    manual: int = 0
    failed: int = 0
    gear: int = 0
    photos: int = 0
    version: str = ""
    errors: list[str] = field(default_factory=list)
    started_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None
    task: asyncio.Task | None = None

    def view(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "message": self.message,
            "total": self.total,
            "done": self.done,
            "new": self.new,
            "linked": self.linked,
            "updated": self.updated,
            "manual": self.manual,
            "failed": self.failed,
            "gear": self.gear,
            "photos": self.photos,
            "version": self.version,
            "errors": self.errors,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }

    def error(self, text: str) -> None:
        self.failed += 1
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(text)


JOBS: dict[uuid.UUID, Job] = {}


def running(user_id: uuid.UUID) -> bool:
    j = JOBS.get(user_id)
    return j is not None and j.state == "running"


def start(settings: Settings, user_id: uuid.UUID, url: str, email: str, password: str) -> Job:
    check_base(url)
    job = Job(user_id=user_id)
    JOBS[user_id] = job
    job.task = asyncio.create_task(run(settings, job, url, email, password))
    return job


async def run(settings: Settings, job: Job, url: str, email: str, password: str) -> None:
    try:
        async with httpx.AsyncClient(transport=transport()) as client:
            ft = Ft(client, url)
            await ft.login(email, password)
            await take_over(settings, job, ft)
        job.state = "done"
    except FtError as exc:
        job.state = "failed"
        job.message = str(exc)
    except Exception:  # noqa: BLE001 - de stand moet altijd eindigen
        log.exception("FitTrackee overnemen mislukte")
        job.state = "failed"
        job.message = "onverwachte fout (zie het logboek van het platform)"
    finally:
        job.finished_at = datetime.now(UTC)


async def take_over(settings: Settings, job: Job, ft: Ft) -> None:
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    tz = service.tz_of(settings.timezone)
    try:
        cfg = await ft.get("/api/config")
        job.version = str((cfg.get("data") or {}).get("version") or "")
    except (NotThere, FtError):
        job.version = ""
    sports: dict[int, str] = {}
    try:
        data = await ft.get("/api/sports")
        for s in (data.get("data") or {}).get("sports") or []:
            if isinstance(s, dict) and isinstance(s.get("id"), int):
                sports[s["id"]] = sport_of(str(s.get("label") or ""))
    except NotThere:
        pass
    async with maker() as session:
        gear_map = await take_gear(session, ft, job, sports)
        await session.commit()

    ids: list[str] = []
    page = 1
    while len(ids) < MAX_WORKOUTS:
        try:
            data = await ft.get(
                "/api/workouts", page=page, per_page=PER_PAGE, order="asc", order_by="workout_date"
            )
        except NotThere as exc:
            raise FtError("geen FitTrackee op dit adres (geen workouts)") from exc
        rows = (data.get("data") or {}).get("workouts") or []
        for w in rows:
            if isinstance(w, dict) and isinstance(w.get("id"), str):
                ids.append(w["id"])
        pag = data.get("pagination") or {}
        job.total = int(pag.get("total") or len(ids))
        if not rows or not pag.get("has_next"):
            break
        page += 1
    job.total = len(ids)

    for wid in ids:
        try:
            detail = await ft.get(f"/api/workouts/{wid}")
            items = (detail.get("data") or {}).get("workouts") or []
            w = items[0] if items and isinstance(items[0], dict) else None
            if w is None:
                job.error(f"{wid}: niet gevonden")
            else:
                async with maker() as session:
                    await take_workout(session, settings, ft, job, w, sports, gear_map, tz)
        except NotThere:
            job.error(f"{wid}: niet gevonden")
        except FtError as exc:
            if "aanmelding" in str(exc) or "niet bereikbaar" in str(exc):
                raise
            job.error(f"{wid}: {exc}")
        job.done += 1


async def take_gear(
    session: AsyncSession, ft: Ft, job: Job, sports: dict[int, str]
) -> dict[str, uuid.UUID]:
    """De uitrusting van FitTrackee → die van Sport (op ext_id). Geeft id van FitTrackee → id."""
    try:
        data = await ft.get("/api/equipments")
    except NotThere:
        return {}
    out: dict[str, uuid.UUID] = {}
    have = {
        g.ext_id: g
        for g in await session.scalars(
            select(SportGear).where(
                SportGear.owner_id == job.user_id, SportGear.ext_id.is_not(None)
            )
        )
    }
    for e in (data.get("data") or {}).get("equipments") or []:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        ext = f"fittrackee:{e['id']}"
        wanted = e.get("default_for_sport_ids") or []
        defaults = [sports[i] for i in wanted if isinstance(i, int) and i in sports]
        g = have.get(ext)
        if g is None:
            g = SportGear(
                owner_id=job.user_id,
                name=str(e.get("label") or "Uitrusting")[:120],
                kind=gear_kind((e.get("equipment_type") or {}).get("label")),
                notes=str(e.get("description") or "")[:5000],
                active=bool(e.get("is_active", True)),
                start_distance=0.0,
                default_sports=list(dict.fromkeys(defaults)),
                ext_id=ext,
            )
            session.add(g)
            await session.flush()
            job.gear += 1
        out[str(e["id"])] = g.id
    return out


async def _file(ft: Ft, w: dict[str, Any]) -> tuple[bytes, str] | None:
    """Het originele bestand (GPX, TCX of FIT), anders de GPX van FitTrackee."""
    wid = w["id"]
    ext = str(w.get("original_file") or "").lower().lstrip(".")
    if ext in FILE_FORMATS or not ext:
        data = await ft.raw(f"/api/workouts/{wid}/original/download", MAX_BYTES)
        if data:
            return data, f"fittrackee-{wid}.{ext or 'gpx'}"
    data = await ft.raw(f"/api/workouts/{wid}/gpx/download", MAX_BYTES)
    if data:
        return data, f"fittrackee-{wid}.gpx"
    return None


def _build(owner: uuid.UUID, name: str, data: bytes, tz: ZoneInfo) -> service.Built:
    if name.endswith(".gpx") or name.endswith(".tcx") or name.endswith(".fit"):
        return service.build(owner, name, data, tz)
    raise ParseError("onbekend formaat")


async def take_workout(
    session: AsyncSession,
    settings: Settings,
    ft: Ft,
    job: Job,
    w: dict[str, Any],
    sports: dict[int, str],
    gear_map: dict[str, uuid.UUID],
    tz: ZoneInfo,
) -> None:
    owner = job.user_id
    ext = f"fittrackee:{w['id']}"
    title = str(w.get("title") or "").strip()
    label = title or w["id"]
    sid = w.get("sport_id")
    sport = sports.get(sid, "other") if isinstance(sid, int) else "other"
    row = await session.scalar(
        select(SportActivity).where(SportActivity.owner_id == owner, SportActivity.ext_id == ext)
    )
    fresh = row is None
    if row is None:
        built = None
        with_file = bool(w.get("with_file") or w.get("original_file") or w.get("with_gpx"))
        if with_file:
            got = await _file(ft, w)
            if got is not None:
                data, name = got
                try:
                    built = await anyio.to_thread.run_sync(_build, owner, name, data, tz)
                except (ParseError, OSError, EOFError, zlib.error):
                    # Het origineel lukt niet (KML, kapot): de GPX van FitTrackee
                    gpx = await ft.raw(f"/api/workouts/{w['id']}/gpx/download", MAX_BYTES)
                    if gpx:
                        try:
                            built = await anyio.to_thread.run_sync(
                                _build, owner, f"fittrackee-{w['id']}.gpx", gpx, tz
                            )
                        except (ParseError, OSError, EOFError, zlib.error):
                            built = None
        if built is not None:
            row = await session.scalar(
                select(SportActivity).where(
                    SportActivity.owner_id == owner, SportActivity.source_sha == built.sha
                )
            )
            if row is not None:
                job.linked += 1
            else:
                row = built.row
                session.add(row)
                job.new += 1
        else:
            row = _manual(owner, w, sport, tz)
            if row is None:
                job.error(f"{label}: geen bestand en geen datum of duur")
                return
            session.add(row)
            job.manual += 1
    else:
        job.updated += 1

    row.ext_id = ext
    if fresh:
        if title:
            row.name = title[:255]
        notes = notes_of(w)
        if notes and not (row.notes or "").strip():
            row.notes = notes
    before = (row.meta or {}).get("fittrackee") or {}
    if row.sport != sport and (fresh or before.get("sport") != sport):
        row.sport = sport
        if row.points >= 2:
            if "track" not in row.__dict__:
                await session.refresh(row, ["track"])
            service.reanalyse(row)
    if row.calories is None:
        row.calories = num(w.get("calories"))
    meta = dict(row.meta or {})
    meta["fittrackee"] = {
        "id": w["id"],
        "sport": sport,
        "description": w.get("description"),
        "weather_start": w.get("weather_start"),
        "weather_end": w.get("weather_end"),
    }
    row.meta = meta
    await session.flush()

    ids = [gear_map[str(e["id"])] for e in w.get("equipments") or []
           if isinstance(e, dict) and str(e.get("id")) in gear_map]  # fmt: skip
    if ids or fresh:
        await gear_mod.set_for(session, owner, row.id, ids)
    await session.commit()

    media = [m for m in w.get("media_attachments") or [] if isinstance(m, dict) and m.get("id")]
    if media:
        await take_photos(session, settings, ft, job, row, media)


async def take_photos(
    session: AsyncSession,
    settings: Settings,
    ft: Ft,
    job: Job,
    row: SportActivity,
    media: list[dict[str, Any]],
) -> None:
    """De foto's in Bestanden (Sport/FitTrackee/<datum> <titel>) en gekoppeld (meta photos)."""
    from fastapi import HTTPException

    from app.routers.files import place_file, room_left
    from app.routers.office_new import Gone, target_folder
    from app.storage import BlobStore, TooLarge

    meta = dict(row.meta or {})
    done: dict[str, str] = dict(meta.get("photos_ft") or {})
    todo = [m for m in media if str(m["id"]) not in done]
    if not todo:
        return
    user = await session.get(User, row.owner_id)
    if user is None or user.root_id is None:
        return
    sport_dir = await _subfolder(session, user, user.root_id, "Sport")
    ft_dir = await _subfolder(session, user, sport_dir, "FitTrackee")
    day = (row.day.isoformat() + " ") if row.day else ""
    folder = await _subfolder(session, user, ft_dir, folder_name(f"{day}{row.name}"))
    await session.commit()
    blobs = BlobStore(settings.blob_dir)
    for m in todo:
        url = str(m.get("url") or "")
        name = url.rsplit("/", 1)[-1] if "/media/" in url else ""
        if not name or "/" in name or name.startswith("."):
            continue
        try:
            target = await target_folder(session, user, folder)
        except (HTTPException, Gone):
            job.error(f"{row.name}: de map voor de foto's is er niet meer")
            return
        left = await room_left(session, target.owner)
        await session.commit()
        if left is not None and left <= 0:
            job.error(f"{row.name}: foto past niet meer in je opslag")
            return
        data = await ft.raw(f"/media/{name}", MAX_PHOTO)
        if not data:
            job.error(f"{row.name}: foto {name} niet gevonden")
            continue

        async def chunks(data: bytes = data):
            yield data

        try:
            tmp, sha, size = await blobs.receive(chunks(), min(left or MAX_PHOTO, MAX_PHOTO))
        except TooLarge:
            job.error(f"{row.name}: foto past niet meer in je opslag")
            return
        try:
            target = await target_folder(session, user, folder)
            node = await place_file(
                session, blobs, target.owner, target.parent, name, "rename", sha, size, tmp,
                actor=user, guard=target.guard, tz=settings.timezone,
            )  # fmt: skip
            await session.commit()
        finally:
            await anyio.Path(tmp).unlink(missing_ok=True)
        done[str(m["id"])] = str(node.id)
        job.photos += 1
    fresh = await session.get(SportActivity, row.id)
    if fresh is None:
        return
    meta = dict(fresh.meta or {})
    meta["photos_ft"] = done
    meta["photos"] = list(dict.fromkeys([*(meta.get("photos") or []), *done.values()]))
    meta["photos_folder"] = str(folder)
    fresh.meta = meta
    await session.commit()


async def _subfolder(session: AsyncSession, user: User, parent: uuid.UUID, name: str) -> uuid.UUID:
    """De map name in parent: de bestaande, anders een nieuwe (staat er een bestand met die naam:
    "<name> (Sport)")."""
    from app.routers import files

    for candidate in (name, f"{name} (Sport)"):
        existing = await files.sibling(session, parent, candidate)
        if existing is None:
            made = await files.new_folder(parent, files.NewFolder(name=candidate), user, session)
            return made.id
        if existing.kind == "dir" and existing.deleted_at is None:
            return existing.id
    made = await files.new_folder(parent, files.NewFolder(name=f"{name} ({uuid.uuid4().hex[:6]})"),
                                  user, session)  # fmt: skip
    return made.id


def _manual(owner: uuid.UUID, w: dict[str, Any], sport: str, tz: ZoneInfo) -> SportActivity | None:
    """Een workout zonder bestand: een activiteit zonder kaart met de cijfers van FitTrackee."""
    start = parse_when(w.get("workout_date"))
    elapsed = parse_span(w.get("duration"))
    if start is None or not elapsed:
        return None
    moving = parse_span(w.get("moving"))
    distance = (num(w.get("distance")) or 0.0) * 1000
    m = service.Manual(
        sport=sport,
        start=start,
        elapsed=elapsed,
        distance=distance,
        moving=moving,
        gain=num(w.get("ascent")) or 0.0,
        loss=num(w.get("descent")) or 0.0,
        avg_hr=num(w.get("ave_hr")),
        max_hr=num(w.get("max_hr")),
        calories=num(w.get("calories")),
        name=str(w.get("title") or "") or None,
        notes=notes_of(w),
    )
    row = service.manual(owner, m, tz, ext_id=f"fittrackee:{w['id']}")
    row.avg_cad = num(w.get("ave_cadence"))
    row.avg_power = num(w.get("ave_power"))
    speed = num(w.get("max_speed"))
    row.max_speed = speed / 3.6 if speed else 0.0
    return row


def finished_before(job: Job, age: timedelta) -> bool:
    return job.finished_at is not None and datetime.now(UTC) - job.finished_at > age
