"""Weer en Thuis (specificatie §5): adviezen voor de onderdelen van Thuis, alleen uit de
weer-cache (nooit een eigen aanroep naar een bron).

- Planten: vorst of hitte → buitenplanten binnen halen of extra water; genoeg regen gevallen →
  water geven buiten mag je overslaan.
- Huisonderhoud: een geplande buitentaak (dakgoot, schilderen, ...) → de eerste goede dag
  (droog, weinig wind).
- Voertuigen: vorst 's ochtends → ruiten krabben.
- Afvalkalender: storm de avond voor een ophaling → container vastzetten.
Verbruik (graaddagen, zonuren) leest de geschiedenis (dienst._history) via de API.
Elk advies alleen als het onderdeel van Thuis aan staat.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.weer import regels, taal

OUTDOOR = re.compile(r"buiten|tuin|terras|balkon|gevel|oprit|vijver|moestuin", re.I)
OUTDOOR_WORK = re.compile(
    r"dakgoot|goot|dak|schilder|verf|gevel|gras|maai|haag|snoei|tuin|ramen|terras|oprit|"
    r"hogedruk|buiten|beits|onkruid|zonnepane",
    re.I,
)
WET_MM = 5.0
STORM_KMH = 60.0


def _on(plugin_id: str) -> bool:
    from app import plugins

    return plugins.is_on(plugins.current(), plugin_id)


def _hours(entry: Any) -> list[tuple[datetime, dict[str, Any]]]:
    kort = regels._block(entry, "kort")
    out = []
    for r in (kort or {}).get("data", {}).get("hourly") or []:
        t = regels.t_local(r.get("time"))
        if t is not None:
            out.append((t, r))
    return out


def rain_last_24h(entry: Any, now: datetime) -> float:
    return round(
        sum(
            regels.num(r.get("precipitation")) or 0.0
            for t, r in _hours(entry)
            if now - timedelta(hours=24) <= t <= now
        ),
        1,
    )


def min_temp(entry: Any, start: datetime, end: datetime) -> float | None:
    vals = [
        v
        for t, r in _hours(entry)
        if start <= t <= end and (v := regels.num(r.get("temperature_2m"))) is not None
    ]
    return min(vals) if vals else None


def max_gust(entry: Any, start: datetime, end: datetime) -> float | None:
    vals = [
        v
        for t, r in _hours(entry)
        if start <= t <= end and (v := regels.num(r.get("wind_gusts_10m"))) is not None
    ]
    return max(vals) if vals else None


def good_days(entry: Any, now: datetime, days: int = 7) -> list[str]:
    """Dagen (ISO) die goed zijn voor buitenwerk: droog (< 0,5 mm, kans < 30 %) en weinig
    wind (< 25 km/h, stoten < 45 km/h), niet te koud (max ≥ 5 °C)."""
    dagen = regels._block(entry, "dagen")
    out = []
    for d in (dagen or {}).get("data", {}).get("daily") or []:
        day = d.get("time") or ""
        if not (now.date().isoformat() <= day <= (now.date() + timedelta(days=days)).isoformat()):
            continue
        mm, pop = (
            regels.num(d.get("precipitation_sum")),
            regels.num(d.get("precipitation_probability_max")),
        )
        wind, gust = (
            regels.num(d.get("wind_speed_10m_max")),
            regels.num(d.get("wind_gusts_10m_max")),
        )
        tmax = regels.num(d.get("temperature_2m_max"))
        if (
            (mm or 0) < 0.5
            and (pop or 0) < 30
            and (wind or 0) < 25
            and (gust or 0) < 45
            and (tmax is None or tmax >= 5)
        ):
            out.append(day)
    return out


def _nice_day(day: str, now: datetime) -> str:
    d = date.fromisoformat(day)
    return (
        f"{regels._day_name(day, now)} {d.day}/{d.month}"
        if d > now.date() + timedelta(days=1)
        else regels._day_name(day, now)
    )


def night_window(now: datetime) -> tuple[datetime, datetime]:
    start = now.replace(hour=18, minute=0, second=0, microsecond=0)
    if now.hour < 10:
        start -= timedelta(days=1)
    return start, start + timedelta(hours=16)


async def advice(
    session: AsyncSession,
    user_id: uuid.UUID,
    entry: Any,
    drempels: dict[str, Any],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """De adviezen voor deze gebruiker nu: soort, tekst, link."""
    from app.models import DavCollection, DavObject, HomeItem, HomeReminder

    now = now or regels.local_now()
    out: list[dict[str, Any]] = []
    if not _on("thuis") or regels._block(entry, "kort") is None:
        return out
    frost_limit = float(drempels.get("vorst_grens", 0.0))
    n0, n1 = night_window(now)
    night_min = min_temp(entry, n0, n1)
    frost = night_min is not None and night_min < frost_limit + 1  # planten: al bij bijna-vorst

    if _on("thuis-planten"):
        plants = (
            (
                await session.execute(
                    select(HomeItem).where(
                        HomeItem.user_id == user_id,
                        HomeItem.kind == "plant",
                        HomeItem.archived.is_(False),
                    )
                )
            )
            .scalars()
            .all()
        )
        outside = [p for p in plants if OUTDOOR.search(str((p.data or {}).get("locatie") or ""))]
        if outside:
            if frost:
                out.append(
                    {
                        "soort": "planten-vorst",
                        "text": taal.tr(
                            f"Vorst vannacht (tot {night_min:.0f} °C): breng {len(outside)} "
                            f"buitenplant{'en' if len(outside) > 1 else ''} binnen.",
                            f"Frost tonight (down to {night_min:.0f} °C): bring {len(outside)} "
                            f"outdoor plant{'s' if len(outside) > 1 else ''} inside.",
                        ),
                        "link": "/thuis/planten",
                    }
                )
            dagen = regels._block(entry, "dagen")
            today = next(
                (
                    d
                    for d in (dagen or {}).get("data", {}).get("daily") or []
                    if d.get("time") == now.date().isoformat()
                ),
                None,
            )
            tmax = regels.num((today or {}).get("temperature_2m_max"))
            if tmax is not None and tmax >= float(drempels.get("hitte_grens", 30.0)) - 2:
                out.append(
                    {
                        "soort": "planten-hitte",
                        "text": taal.tr(
                            f"Warm vandaag (tot {tmax:.0f} °C): geef de buitenplanten extra water.",
                            f"Warm today (up to {tmax:.0f} °C): give the outdoor plants "
                            "extra water.",
                        ),
                        "link": "/thuis/planten",
                    }
                )
            fallen = rain_last_24h(entry, now)
            if fallen >= WET_MM:
                ids = [p.id for p in outside]
                due = (
                    (
                        await session.execute(
                            select(HomeReminder.id).where(
                                HomeReminder.user_id == user_id,
                                HomeReminder.item_id.in_(ids),
                                HomeReminder.key == "water",
                                HomeReminder.active.is_(True),
                                HomeReminder.due <= now.date() + timedelta(days=1),
                            )
                        )
                    )
                    .scalars()
                    .all()
                )
                if due:
                    out.append(
                        {
                            "soort": "planten-regen",
                            "text": taal.tr(
                                f"Er viel {fallen:.0f} mm regen: water geven buiten mag je "
                                "overslaan.",
                                f"{fallen:.0f} mm of rain fell: you can skip watering outside.",
                            ),
                            "link": "/thuis/planten",
                        }
                    )

    if _on("thuis-onderhoud"):
        chores = (
            (
                await session.execute(
                    select(HomeReminder).where(
                        HomeReminder.user_id == user_id,
                        HomeReminder.plugin == "thuis-onderhoud",
                        HomeReminder.active.is_(True),
                        HomeReminder.due <= now.date() + timedelta(days=7),
                    )
                )
            )
            .scalars()
            .all()
        )
        outdoor = [c for c in chores if OUTDOOR_WORK.search(c.title or "")]
        if outdoor:
            days = good_days(entry, now)
            names = ", ".join(sorted({c.title for c in outdoor})[:3])
            if days:
                out.append(
                    {
                        "soort": "buitenwerk",
                        "text": taal.tr(
                            f"Goede dag voor buitenwerk ({names}): {_nice_day(days[0], now)}.",
                            f"Good day for outdoor work ({names}): {_nice_day(days[0], now)}.",
                        ),
                        "link": "/thuis/onderhoud",
                    }
                )

    if _on("thuis-voertuigen"):
        has_car = await session.scalar(
            select(HomeItem.id)
            .where(
                HomeItem.user_id == user_id,
                HomeItem.kind == "vehicle",
                HomeItem.archived.is_(False),
            )
            .limit(1)
        )
        if has_car:
            morning = (now + timedelta(days=1) if now.hour >= 9 else now).replace(
                hour=5, minute=0, second=0, microsecond=0
            )
            m = min_temp(entry, morning, morning + timedelta(hours=4))
            if m is not None and m < frost_limit:
                later = morning.date() > now.date()
                when = taal.tr(
                    "morgenochtend" if later else "vanochtend",
                    "tomorrow morning" if later else "this morning",
                )
                out.append(
                    {
                        "soort": "ruiten",
                        "text": taal.tr(
                            f"Ruiten krabben {when} ({m:.0f} °C).",
                            f"Scrape the windows {when} ({m:.0f} °C).",
                        ),
                        "link": "/thuis/voertuigen",
                    }
                )

    if _on("afvalkalender"):
        tomorrow = now.date() + timedelta(days=1)
        start = datetime.combine(tomorrow, datetime.min.time(), tzinfo=regels.ZONE)
        pickup = await session.scalar(
            select(DavObject.summary)
            .join(DavCollection, DavCollection.id == DavObject.collection_id)
            .where(
                and_(
                    DavCollection.owner_id == user_id,
                    DavCollection.source_url.like("afval:%"),
                    DavObject.deleted.is_(False),
                    DavObject.starts_at >= start - timedelta(hours=2),
                    DavObject.starts_at < start + timedelta(hours=22),
                )
            )
            .limit(1)
        )
        if pickup is not None:
            gust = max_gust(entry, now, start + timedelta(hours=10))
            if gust is not None and gust >= STORM_KMH:
                out.append(
                    {
                        "soort": "afval-storm",
                        "text": taal.tr(
                            f"Morgen ophaling ({pickup or 'afval'}) en windstoten tot "
                            f"{gust:.0f} km/h: zet de container vast.",
                            f"Collection tomorrow ({pickup or 'waste'}) and gusts up to "
                            f"{gust:.0f} km/h: secure the bin.",
                        ),
                        "link": "/agenda",
                    }
                )
    return out
