"""Overnemen uit wger (via zijn REST-API v2, met de API-sleutel van de gebruiker zelf).

Wat er meekomt:

- **lichaamsgewicht** (`/api/v2/weightentry/`): datum en gewicht, in de eenheid van het profiel
  (`/api/v2/userprofile/`, kg of lb; wij bewaren kg);
- **schema's** (`/api/v2/routine/` en `/api/v2/routine/{id}/structure/`, wger 2.3 en later): de
  dagen met hun oefeningen, en per oefening de sets, herhalingen, het gewicht en de rust van de
  eerste week. Een oudere wger zonder routines: dan geen schema's (de rest wel);
- **trainingen** (`/api/v2/workoutsession/`) en **sets** (`/api/v2/workoutlog/`): per sessie
  (of per dag als een set zonder sessie is gelogd) één training met de sets, de notities en de
  indruk;
- **oefeningen** (`/api/v2/exerciseinfo/{id}/`): alleen die in een schema of training staan. Een
  oefening met dezelfde naam als een standaardoefening (of een eigen) wordt die; anders een eigen
  oefening met de naam (Nederlands, anders Engels) en categorie uit wger.

Opnieuw overnemen maakt niets dubbel: trainingen onthouden hun sessie (`wger_id`), schema's
worden vervangen, gewicht per dag overschreven. Fouten zijn `WgerError` met een vaste reden; de
sleutel komt nooit in een fout of log.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    BodyWeight,
    WorkoutExercise,
    WorkoutRoutine,
    WorkoutRoutineItem,
    WorkoutSession,
    WorkoutSet,
)
from app.text import fold
from app.workouts import standard

TIMEOUT = httpx.Timeout(60.0, connect=8.0)
PAGE = 200
MAX_ROWS = 100_000
LB = 0.45359237
MILE = 1609.344

# wger: categorieën van oefeningen (Engels) → de onze
CATEGORY = {
    "abs": "buik",
    "arms": "armen",
    "back": "rug",
    "calves": "benen",
    "cardio": "cardio",
    "chest": "borst",
    "legs": "benen",
    "shoulders": "schouders",
}
EQUIPMENT = {
    "barbell": "stang",
    "sz-bar": "stang",
    "dumbbell": "dumbbell",
    "kettlebell": "kettlebell",
    "gym mat": "lichaam",
    "none (bodyweight exercise)": "lichaam",
    "pull-up bar": "lichaam",
    "resistance band": "band",
    "bench": "",
    "incline bench": "",
    "swiss ball": "",
}


class WgerError(Exception):
    """Een vaste reden, nooit de sleutel."""


@dataclass
class Summary:
    version: str = ""
    weights: int = 0
    exercises: int = 0
    routines: int = 0
    sessions: int = 0
    sets: int = 0
    skipped: int = 0
    no_routines: bool = False
    notes: list[str] = field(default_factory=list)


def check_base(base: str) -> str:
    parts = urlsplit(base.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query:
        raise WgerError("ongeldig adres van wger")
    out = base.strip().rstrip("/")
    # Wie het adres van de API plakt: dat stuk hoort er niet bij
    for tail in ("/api/v2", "/api"):
        if out.endswith(tail):
            out = out[: -len(tail)]
    return out


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie."""
    return None


class NotThere(Exception):
    pass


class Wger:
    def __init__(self, client: httpx.AsyncClient, base: str, key: str):
        self._client = client
        self._base = check_base(base)
        self._key = key

    async def get(self, path: str, **params: Any) -> Any:
        try:
            resp = await self._client.get(
                self._base + path,
                params=params,
                headers={"Authorization": f"Token {self._key}", "Accept": "application/json"},
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.TimeoutException as exc:
            raise WgerError("wger antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise WgerError("wger is niet bereikbaar") from exc
        if resp.status_code in (401, 403):
            raise WgerError("wger weigert de API-sleutel")
        if resp.status_code == 404:
            raise NotThere(path)
        if resp.status_code >= 300:
            raise WgerError(f"wger gaf HTTP {resp.status_code}")
        try:
            return resp.json()
        except ValueError as exc:
            raise WgerError("geen wger op dit adres (geen JSON)") from exc

    async def pages(self, path: str, **params: Any) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        offset = 0
        while True:
            data = await self.get(path, limit=PAGE, offset=offset, **params)
            if isinstance(data, list):
                return [d for d in data if isinstance(d, dict)]
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise WgerError("geen wger op dit adres (onverwacht antwoord)")
            rows = [d for d in data["results"] if isinstance(d, dict)]
            out.extend(rows)
            if not data.get("next") or not rows or len(out) >= MAX_ROWS:
                return out
            offset += len(rows)


# --- omzetten -------------------------------------------------------------------------------


def num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(Decimal(str(value)))
    except (InvalidOperation, ValueError):
        return None


def parse_day(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def parse_dt(value: Any, tz: ZoneInfo) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        d = parse_day(value)
        return datetime.combine(d, time(12), tz) if d else None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)
    return dt


def kg(value: float | None, unit: Any, profile_lb: bool) -> float | None:
    """wger weight_unit: 1 kg, 2 lb (andere eenheden, zoals platen of km/u, nemen we niet)."""
    if value is None:
        return None
    if unit in (None, 1, "1"):
        return round(value * LB, 2) if (unit is None and profile_lb) else value
    if unit in (2, "2"):
        return round(value * LB, 2)
    return None


def reps_of(value: float | None, unit: Any) -> tuple[int | None, int | None, float | None]:
    """wger repetitions_unit → (herhalingen, seconden, meter). 1 herhalingen, 2 tot falen,
    3 seconden, 4 minuten, 5 mijl, 6 km."""
    if value is None:
        return None, None, None
    u = int(unit) if str(unit).isdigit() else 1
    if u == 3:
        return None, round(value), None
    if u == 4:
        return None, round(value * 60), None
    if u == 5:
        return None, None, round(value * MILE, 1)
    if u == 6:
        return None, None, round(value * 1000, 1)
    if u == 2:
        return None, None, None
    return round(value), None, None


def first_value(configs: Any) -> float | None:
    """De waarde van de eerste week (de laagste iteratie) uit een lijst configs van wger."""
    if not isinstance(configs, list):
        return None
    rows = [c for c in configs if isinstance(c, dict) and num(c.get("value")) is not None]
    if not rows:
        return None
    rows.sort(key=lambda c: c.get("iteration") or 0)
    return num(rows[0].get("value"))


def _fmt(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


# --- overnemen ------------------------------------------------------------------------------


class Exercises:
    """Van een oefening in wger naar die van ons (één keer opvragen per oefening)."""

    def __init__(self, session: AsyncSession, owner: uuid.UUID, api: Wger, langs: dict[int, str]):
        self.session = session
        self.owner = owner
        self.api = api
        self.langs = langs
        self.cache: dict[int, uuid.UUID] = {}
        self.by_name: dict[str, uuid.UUID] = {}
        self.by_wger: dict[int, uuid.UUID] = {}
        self.created = 0

    async def load(self) -> None:
        await standard.ensure(self.session)
        rows = (
            await self.session.scalars(
                select(WorkoutExercise).where(
                    (WorkoutExercise.owner_id == self.owner) | WorkoutExercise.owner_id.is_(None)
                )
            )
        ).all()
        # Eigen oefeningen winnen van standaard bij dezelfde naam
        for e in sorted(rows, key=lambda e: e.owner_id is not None):
            for n in (e.name, e.name_en):
                if n:
                    self.by_name[fold(n).strip()] = e.id
            if e.wger_id is not None and e.owner_id == self.owner:
                self.by_wger[e.wger_id] = e.id

    async def get(self, wger_id: int) -> uuid.UUID:
        if wger_id in self.cache:
            return self.cache[wger_id]
        if wger_id in self.by_wger:
            self.cache[wger_id] = self.by_wger[wger_id]
            return self.by_wger[wger_id]
        names: dict[str, str] = {}
        cat = ""
        equipment = ""
        try:
            info = await self.api.get(f"/api/v2/exerciseinfo/{wger_id}/")
        except NotThere:
            info = {}
        if isinstance(info, dict):
            for tr in info.get("translations") or info.get("exercises") or []:
                if isinstance(tr, dict) and tr.get("name"):
                    lang = self.langs.get(tr.get("language"), str(tr.get("language")))
                    names.setdefault(lang, str(tr["name"]).strip())
            if not names and info.get("name"):
                names["en"] = str(info["name"]).strip()
            c = info.get("category")
            if isinstance(c, dict):
                cat = CATEGORY.get(str(c.get("name", "")).lower(), "")
            eq = info.get("equipment")
            if isinstance(eq, list) and eq and isinstance(eq[0], dict):
                equipment = EQUIPMENT.get(str(eq[0].get("name", "")).lower(), "")
        nl = names.get("nl")
        en = names.get("en")
        name = (nl or en or next(iter(names.values()), "") or f"wger-oefening {wger_id}")[:120]
        for n in (nl, en):
            if n and fold(n).strip() in self.by_name:
                found = self.by_name[fold(n).strip()]
                self.cache[wger_id] = found
                return found
        ex = WorkoutExercise(
            owner_id=self.owner,
            name=name,
            name_en=(en or "")[:120] if en != name else "",
            category=cat or "overig",
            equipment=equipment,
            kind="weight",
            notes="",
            wger_id=wger_id,
        )
        self.session.add(ex)
        await self.session.flush()
        self.created += 1
        self.cache[wger_id] = ex.id
        self.by_name[fold(name).strip()] = ex.id
        return ex.id


async def take_over(
    session: AsyncSession, owner: uuid.UUID, base: str, key: str, tz: ZoneInfo
) -> Summary:
    if not key.strip():
        raise WgerError("geen API-sleutel")
    out = Summary()
    async with httpx.AsyncClient(transport=transport()) as client:
        api = Wger(client, base, key.strip())
        try:
            ver = await api.get("/api/v2/version/")
            out.version = str(ver)[:40] if isinstance(ver, str | int | float) else ""
        except NotThere:
            pass  # een oudere wger kent dit niet

        profile_lb = False
        try:
            prof = await api.get("/api/v2/userprofile/")
            if isinstance(prof, dict) and isinstance(prof.get("results"), list):
                prof = prof["results"][0] if prof["results"] else {}
            if isinstance(prof, dict):
                profile_lb = str(prof.get("weight_unit", "kg")).lower() == "lb"
        except NotThere:
            pass

        langs: dict[int, str] = {}
        try:
            for lang in await api.pages("/api/v2/language/"):
                if isinstance(lang.get("id"), int):
                    langs[lang["id"]] = str(lang.get("short_name", ""))
        except NotThere:
            pass

        # Lichaamsgewicht
        try:
            entries = await api.pages("/api/v2/weightentry/")
        except NotThere:
            entries = []
        have = {
            w.day: w
            for w in (
                await session.scalars(select(BodyWeight).where(BodyWeight.owner_id == owner))
            ).all()
        }
        for e in entries:
            d = parse_day(e.get("date"))
            w = num(e.get("weight"))
            if d is None or w is None or w <= 0:
                out.skipped += 1
                continue
            w = round(w * LB, 2) if profile_lb else w
            if d in have:
                have[d].weight = w
            else:
                have[d] = BodyWeight(owner_id=owner, day=d, weight=w, note="")
                session.add(have[d])
            out.weights += 1

        ex = Exercises(session, owner, api, langs)
        await ex.load()

        # Schema's
        routine_ids: dict[int, uuid.UUID] = {}
        try:
            routines = await api.pages("/api/v2/routine/")
        except NotThere:
            routines = []
            out.no_routines = True
        for r in routines:
            rid = r.get("id")
            if not isinstance(rid, int) or r.get("is_template"):
                continue
            try:
                struct = await api.get(f"/api/v2/routine/{rid}/structure/")
            except NotThere:
                struct = {}
            mine = await session.scalar(
                select(WorkoutRoutine).where(
                    WorkoutRoutine.owner_id == owner, WorkoutRoutine.wger_id == rid
                )
            )
            if mine is None:
                mine = WorkoutRoutine(owner_id=owner, wger_id=rid, archived=False)
                session.add(mine)
            mine.name = (str(r.get("name") or "") or f"Schema {rid}")[:100]
            mine.description = str(r.get("description") or "")
            mine.updated_at = datetime.now(UTC)
            await session.flush()
            await session.execute(
                delete(WorkoutRoutineItem).where(WorkoutRoutineItem.routine_id == mine.id)
            )
            pos = 0
            days = struct.get("days") if isinstance(struct, dict) else None
            for di, day in enumerate(days if isinstance(days, list) else []):
                if not isinstance(day, dict) or day.get("is_rest"):
                    continue
                label = (str(day.get("name") or "") or f"Dag {di + 1}")[:60]
                for slot in day.get("slots") or []:
                    for entry in (slot.get("entries") if isinstance(slot, dict) else None) or []:
                        if not isinstance(entry, dict) or not isinstance(
                            entry.get("exercise"), int
                        ):
                            continue
                        sets = first_value(entry.get("set_nr_configs"))
                        reps = first_value(entry.get("repetitions_configs"))
                        reps_max = first_value(entry.get("max_repetitions_configs"))
                        weight = kg(
                            first_value(entry.get("weight_configs")),
                            entry.get("weight_unit"),
                            profile_lb,
                        )
                        rest = first_value(entry.get("rest_configs"))
                        reps_txt = ""
                        if reps is not None:
                            reps_txt = _fmt(reps)
                            if reps_max is not None and reps_max > reps:
                                reps_txt += f"-{_fmt(reps_max)}"
                        session.add(
                            WorkoutRoutineItem(
                                routine_id=mine.id,
                                day=label,
                                position=pos,
                                exercise_id=await ex.get(entry["exercise"]),
                                sets=max(1, min(20, int(sets or 1))),
                                reps=reps_txt[:20],
                                weight=weight,
                                rest_s=int(rest) if rest else None,
                                note=str(entry.get("comment") or "")[:300],
                            )
                        )
                        pos += 1
            routine_ids[rid] = mine.id
            out.routines += 1

        # Trainingen en sets
        try:
            sessions = {s.get("id"): s for s in await api.pages("/api/v2/workoutsession/")}
        except NotThere:
            sessions = {}
        try:
            logs = await api.pages("/api/v2/workoutlog/")
        except NotThere:
            logs = []
        groups: dict[str, list[dict[str, Any]]] = {}
        for log in logs:
            sid = log.get("session")
            d = parse_day(log.get("date"))
            if sid is not None:
                k = f"s:{sid}"
            elif d is not None:
                k = f"d:{d.isoformat()}"
            else:
                out.skipped += 1
                continue
            groups.setdefault(k, []).append(log)
        # Sessies zonder sets (alleen een notitie) komen ook mee
        for sid in sessions:
            groups.setdefault(f"s:{sid}", [])
        known = set(
            (
                await session.scalars(
                    select(WorkoutSession.wger_id).where(
                        WorkoutSession.owner_id == owner, WorkoutSession.wger_id.is_not(None)
                    )
                )
            ).all()
        )
        for k, rows in groups.items():
            if k[:60] in known:
                continue
            s = sessions.get(_key_id(k)) if k.startswith("s:") else None
            start = None
            end = None
            if isinstance(s, dict):
                start = parse_dt(s.get("datetime_start"), tz)
                end = parse_dt(s.get("datetime_end"), tz)
                if start is None and parse_day(s.get("date")):
                    d = parse_day(s.get("date"))
                    assert d is not None
                    start = _at(d, s.get("time_start"), tz)
                    end = _at(d, s.get("time_end"), tz) if s.get("time_end") else None
            if start is None and rows:
                start = min(
                    (parse_dt(r.get("date"), tz) for r in rows if parse_dt(r.get("date"), tz)),
                    default=None,
                )
            if start is None and k.startswith("d:"):
                start = datetime.combine(date.fromisoformat(k[2:]), time(12), tz)
            if start is None:
                out.skipped += 1
                continue
            if not rows and not (isinstance(s, dict) and s.get("notes")):
                continue
            impression = None
            if isinstance(s, dict) and str(s.get("impression", "")).isdigit():
                impression = max(1, min(3, int(s["impression"])))
            routine = s.get("routine") if isinstance(s, dict) else None
            ws = WorkoutSession(
                owner_id=owner,
                routine_id=routine_ids.get(routine) if isinstance(routine, int) else None,
                day="",
                name="",
                started_at=start,
                ended_at=end if end and end >= start else None,
                notes=str((s or {}).get("notes") or "") if isinstance(s, dict) else "",
                impression=impression,
                wger_id=k[:60],
            )
            session.add(ws)
            await session.flush()
            rows.sort(key=lambda r: (str(r.get("date") or ""), str(r.get("id") or "")))
            for pos, r in enumerate(rows):
                if not isinstance(r.get("exercise"), int):
                    out.skipped += 1
                    continue
                reps, secs, dist = reps_of(num(r.get("repetitions")), r.get("repetitions_unit"))
                session.add(
                    WorkoutSet(
                        session_id=ws.id,
                        exercise_id=await ex.get(r["exercise"]),
                        position=pos,
                        reps=reps,
                        weight=kg(num(r.get("weight")), r.get("weight_unit"), profile_lb),
                        seconds=secs,
                        distance=dist,
                        rir=num(r.get("rir")),
                        done=True,
                        note=str(r.get("notes") or "")[:200],
                    )
                )
                out.sets += 1
            out.sessions += 1
        out.exercises = ex.created
    await session.commit()
    return out


def _key_id(k: str) -> Any:
    v = k[2:]
    return int(v) if v.isdigit() else v


def _at(d: date, t: Any, tz: ZoneInfo) -> datetime:
    if isinstance(t, str) and len(t) >= 5:
        try:
            return datetime.combine(d, time.fromisoformat(t[:8]), tz)
        except ValueError:
            pass
    return datetime.combine(d, time(12), tz)
