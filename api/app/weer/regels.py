"""Zuivere regels van de plugin weer (getest zonder bron of database): de zin "regen binnen het
uur", de samenvatting voor de Start-tegel, de volledige voorspelling en de eigen drempels."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.weer import cache, codes, taal

ZONE = ZoneInfo("Europe/Brussels")
DRY_MM = 0.1  # per kwartier: minder is droog

DREMPELS: dict[str, Any] = {
    "vorst": True,
    "vorst_grens": 0.0,
    "wind": True,
    "wind_grens": 75.0,
    "regen": True,
    "regen_grens": 10.0,
    "hitte": True,
    "hitte_grens": 30.0,
}
LEVEL_PRIO = {"red": 5, "orange": 4, "yellow": 3}
LEVEL_RANK = {"yellow": 1, "orange": 2, "red": 3}


def local_now() -> datetime:
    return datetime.now(ZONE)


def t_local(text: object) -> datetime | None:
    """Een tijd van Open-Meteo ("2026-12-08T14:30", al in Europe/Brussels) of ISO met zone."""
    if not isinstance(text, str):
        return None
    try:
        d = datetime.fromisoformat(text)
    except ValueError:
        return None
    return d.replace(tzinfo=ZONE) if d.tzinfo is None else d.astimezone(ZONE)


def num(v: object) -> float | None:
    try:
        f = float(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # NaN


def _intensity(mm_per_15: float) -> str:
    per_hour = mm_per_15 * 4
    if per_hour < 2.5:
        return taal.tr("lichte regen", "light rain")
    if per_hour < 8:
        return taal.tr("regen", "rain")
    return taal.tr("zware regen", "heavy rain")


def rain_sentence(minutely: list[dict[str, Any]], now: datetime | None = None) -> str:
    """ "Droog tot 14:30, daarna lichte regen", "Lichte regen tot 15:00, daarna droog", "Droog de
    komende 3 uur". Leeg als er geen kwartierdata is."""
    now = now or local_now()
    start = now - timedelta(minutes=15)
    rows = [
        (t, num(r.get("precipitation")) or 0.0)
        for r in minutely
        if (t := t_local(r.get("time"))) is not None and t > start
    ]
    if not rows:
        return ""
    hours = max(1, round((rows[-1][0] - rows[0][0] + timedelta(minutes=15)).total_seconds() / 3600))
    wet_now = rows[0][1] >= DRY_MM
    for t, mm in rows[1:]:
        if (mm >= DRY_MM) != wet_now:
            hhmm = t.strftime("%H:%M")
            if wet_now:
                what = _intensity(max(m for _, m in rows if _ <= t))
                what = f"{what[0].upper()}{what[1:]}"
                return taal.tr(f"{what} tot {hhmm}, daarna droog", f"{what} until {hhmm}, then dry")
            what = _intensity(mm)
            return taal.tr(f"Droog tot {hhmm}, daarna {what}", f"Dry until {hhmm}, then {what}")
    if wet_now:
        what = _intensity(max(m for _, m in rows))
        what = f"{what[0].upper()}{what[1:]}"
        return taal.tr(f"{what} de komende {hours} uur", f"{what} for the next {hours} h")
    return taal.tr(f"Droog de komende {hours} uur", f"Dry for the next {hours} h")


def _block(entry: Any, name: str) -> dict[str, Any] | None:
    b = (entry or {}).get(name) if isinstance(entry, dict) else None
    return b if isinstance(b, dict) and cache.fresh(b) and isinstance(b.get("data"), dict) else None


def _today_row(daily: list[dict[str, Any]], day: date) -> dict[str, Any] | None:
    return next((d for d in daily if d.get("time") == day.isoformat()), None)


def current_visibility(hourly: list[dict[str, Any]], now: datetime) -> float | None:
    hour = now.replace(minute=0, second=0, microsecond=0)
    for r in hourly:
        if t_local(r.get("time")) == hour:
            return num(r.get("visibility"))
    return None


def top_warning(warnings: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not warnings:
        return None
    w = _lang(max(warnings, key=lambda x: LEVEL_RANK.get(x.get("level"), 0)))
    return {
        "level": w["level"],
        "kind": w.get("kind"),
        "headline": w.get("headline") or w.get("event"),
    }


def _lang(w: dict[str, Any]) -> dict[str, Any]:
    """Een waarschuwing met event en headline in de huidige taal (de Engelse uit de feed)."""
    if not taal.en():
        return w
    return {
        **w,
        "event": w.get("event_en") or w.get("event"),
        "headline": w.get("headline_en") or w.get("headline"),
    }


def active_warnings(alarm: Any, province: str, now: datetime | None = None) -> list[dict[str, Any]]:
    """De waarschuwingen voor deze provincie die nog niet voorbij zijn."""
    from app.weer.bron import for_province

    data = (alarm or {}).get("data") if isinstance(alarm, dict) else None
    items = (data or {}).get("items") if isinstance(data, dict) else None
    now = now or local_now()
    out = []
    for w in for_province(items or [], province):
        end = t_local(w.get("expires"))
        if end is not None and end < now:
            continue
        out.append(w)
    out.sort(key=lambda w: (-LEVEL_RANK.get(w["level"], 0), str(w.get("onset") or "")))
    return out


def summary(
    loc: dict[str, Any], entry: Any, alarm: Any, attribution: str, now: datetime | None = None
) -> dict[str, Any]:
    """De samenvatting (Start-tegel, homepage, Android): uit de cache, nooit uit een bron."""
    now = now or local_now()
    kort = _block(entry, "kort")
    dagen = _block(entry, "dagen")
    out: dict[str, Any] = {
        "location": loc,
        "updated": (kort or {}).get("at"),
        "available": kort is not None,
        "attribution": attribution,
    }
    if kort:
        c = kort["data"].get("current") or {}
        text, icon = codes.describe(c.get("weather_code"), c.get("is_day"))
        out.update(
            temp=num(c.get("temperature_2m")),
            feels=num(c.get("apparent_temperature")),
            text=text,
            icon=icon,
            is_day=c.get("is_day") not in (0, False),
            rain=rain_sentence(kort["data"].get("minutely") or [], now),
        )
    if dagen:
        today = _today_row(dagen["data"].get("daily") or [], now.date())
        if today:
            out.update(
                min=num(today.get("temperature_2m_min")), max=num(today.get("temperature_2m_max"))
            )
    out["warning"] = top_warning(active_warnings(alarm, str(loc.get("province") or ""), now))
    return out


def forecast(
    loc: dict[str, Any], entry: Any, alarm: Any, attribution: str, now: datetime | None = None
) -> dict[str, Any]:
    """Alles voor de Weer-pagina, uit de cache."""
    now = now or local_now()
    kort, dagen, lucht = _block(entry, "kort"), _block(entry, "dagen"), _block(entry, "lucht")
    out = summary(loc, entry, alarm, attribution, now)
    out["updated_days"] = (dagen or {}).get("at")
    if kort:
        c = kort["data"].get("current") or {}
        hourly = kort["data"].get("hourly") or []
        wind = num(c.get("wind_speed_10m"))
        out["current"] = {
            "temp": num(c.get("temperature_2m")),
            "feels": num(c.get("apparent_temperature")),
            "feels_text": codes.feels_like_text(
                c.get("temperature_2m"),
                c.get("apparent_temperature"),
                wind,
                c.get("relative_humidity_2m"),
            ),
            "humidity": num(c.get("relative_humidity_2m")),
            "pressure": num(c.get("pressure_msl")),
            "clouds": num(c.get("cloud_cover")),
            "visibility_km": (
                round(v / 1000, 1) if (v := current_visibility(hourly, now)) is not None else None
            ),
            "wind": wind,
            "gusts": num(c.get("wind_gusts_10m")),  # kan ontbreken: dan null, geen fout
            "wind_deg": num(c.get("wind_direction_10m")),
            "wind_dir": codes.wind_dir(c.get("wind_direction_10m")),
            "beaufort": codes.beaufort(wind),
            "uv": num(c.get("uv_index")),
            "precipitation": num(c.get("precipitation")),
        }
        start = now.replace(minute=0, second=0, microsecond=0)
        hours = []
        for r in hourly:
            t = t_local(r.get("time"))
            if t is None or t < start or len(hours) >= 48:
                continue
            text, icon = codes.describe(r.get("weather_code"), r.get("is_day"))
            hours.append(
                {
                    "time": r["time"],
                    "temp": num(r.get("temperature_2m")),
                    "pop": num(r.get("precipitation_probability")),
                    "mm": num(r.get("precipitation")),
                    "wind": num(r.get("wind_speed_10m")),
                    "gusts": num(r.get("wind_gusts_10m")),
                    "wind_dir": codes.wind_dir(r.get("wind_direction_10m")),
                    "text": text,
                    "icon": icon,
                }
            )
        out["hourly"] = hours
        out["minutely"] = [
            {"time": r.get("time"), "mm": num(r.get("precipitation"))}
            for r in kort["data"].get("minutely") or []
        ]
    if dagen:
        days = []
        for d in dagen["data"].get("daily") or []:
            if (d.get("time") or "") < now.date().isoformat():
                continue
            text, icon = codes.describe(d.get("weather_code"))
            sun = num(d.get("sunshine_duration"))
            days.append(
                {
                    "date": d["time"],
                    "min": num(d.get("temperature_2m_min")),
                    "max": num(d.get("temperature_2m_max")),
                    "mm": num(d.get("precipitation_sum")),
                    "pop": num(d.get("precipitation_probability_max")),
                    "wind": num(d.get("wind_speed_10m_max")),
                    "gusts": num(d.get("wind_gusts_10m_max")),
                    "wind_dir": codes.wind_dir(d.get("wind_direction_10m_dominant")),
                    "sunrise": d.get("sunrise"),
                    "sunset": d.get("sunset"),
                    "uv": num(d.get("uv_index_max")),
                    "sun_hours": round(sun / 3600, 1) if sun is not None else None,
                    "text": text,
                    "icon": icon,
                }
            )
        out["daily"] = days
    if lucht:
        a = lucht["data"].get("air") or {}
        out["air"] = {k: num(v) for k, v in a.items() if k != "time"}
        out["updated_air"] = lucht.get("at")
    out["warnings"] = [
        _lang(w) for w in active_warnings(alarm, str(loc.get("province") or ""), now)
    ]
    out["updated_warnings"] = (alarm or {}).get("at") if isinstance(alarm, dict) else None
    out["moon"] = codes.moon(now)
    return out


def aqi_text(aqi: object) -> str:
    v = num(aqi)
    if v is None:
        return ""
    for limit, name, name_en in (
        (20, "goed", "good"),
        (40, "redelijk", "fair"),
        (60, "matig", "moderate"),
        (80, "slecht", "poor"),
        (100, "zeer slecht", "very poor"),
    ):
        if v <= limit:
            return taal.tr(name, name_en)
    return taal.tr("extreem slecht", "extremely poor")


# --- eigen drempels (§3) ---


def merge_drempels(raw: Any) -> dict[str, Any]:
    out = dict(DREMPELS)
    if isinstance(raw, dict):
        for k, default in DREMPELS.items():
            v = raw.get(k)
            if isinstance(default, bool):
                if isinstance(v, bool):
                    out[k] = v
            elif (f := num(v)) is not None:
                out[k] = max(-40.0, min(200.0, f))
    return out


def thresholds(
    entry: Any, drempels: dict[str, Any], now: datetime | None = None
) -> list[dict[str, Any]]:
    """Welke eigen drempels de komende uren gehaald worden: soort, datum (van het begin), tot
    wanneer, de waarde en een zin. Uit de cache van één locatie."""
    now = now or local_now()
    kort, dagen = _block(entry, "kort"), _block(entry, "dagen")
    out: list[dict[str, Any]] = []
    hours = []
    if kort:
        for r in kort["data"].get("hourly") or []:
            t = t_local(r.get("time"))
            if t is not None and now - timedelta(hours=1) <= t <= now + timedelta(hours=24):
                hours.append((t, r))
    if drempels.get("vorst") and hours:
        # De komende nacht: van 18:00 vandaag (of nu) tot 10:00 morgen
        night_start = now.replace(hour=18, minute=0, second=0, microsecond=0)
        if now.hour < 10:
            night_start -= timedelta(days=1)
        night_end = night_start + timedelta(hours=16)
        cold = [
            (t, v)
            for t, r in hours
            if night_start <= t <= night_end and (v := num(r.get("temperature_2m"))) is not None
        ]
        if cold:
            t_min, v_min = min(cold, key=lambda x: x[1])
            if v_min < float(drempels["vorst_grens"]):
                out.append(
                    {
                        "soort": "vorst",
                        "datum": night_end.date().isoformat(),
                        "until": night_end.isoformat(),
                        "value": v_min,
                        "text": taal.tr(
                            f"Vorst verwacht: tot {v_min:.0f} °C rond {t_min:%H:%M}. Ruiten "
                            "krabben en gevoelige planten binnen halen.",
                            f"Frost expected: down to {v_min:.0f} °C around {t_min:%H:%M}. "
                            "Scrape the windows and bring tender plants inside.",
                        ),
                    }
                )
    if drempels.get("wind") and hours:
        gusty = [
            (t, v)
            for t, r in hours
            if (v := num(r.get("wind_gusts_10m"))) is not None and v > float(drempels["wind_grens"])
        ]
        if gusty:
            first = gusty[0][0]
            top = max(v for _, v in gusty)
            out.append(
                {
                    "soort": "storm",
                    "datum": first.date().isoformat(),
                    "until": (gusty[-1][0] + timedelta(hours=1)).isoformat(),
                    "value": top,
                    "text": taal.tr(
                        f"Windstoten tot {top:.0f} km/h vanaf {first:%H:%M}.",
                        f"Gusts up to {top:.0f} km/h from {first:%H:%M}.",
                    ),
                }
            )
    if drempels.get("regen") and hours:
        grens = float(drempels["regen_grens"])
        mm = [
            (t, num(r.get("precipitation")) or 0.0)
            for t, r in hours
            if t >= now - timedelta(minutes=59)
        ]
        for i in range(len(mm)):
            total = sum(v for _, v in mm[i : i + 3])
            if total > grens:
                out.append(
                    {
                        "soort": "regen",
                        "datum": mm[i][0].date().isoformat(),
                        "until": (mm[min(i + 2, len(mm) - 1)][0] + timedelta(hours=1)).isoformat(),
                        "value": round(total, 1),
                        "text": taal.tr(
                            f"Hevige regen: {total:.0f} mm in 3 uur vanaf {mm[i][0]:%H:%M}.",
                            f"Heavy rain: {total:.0f} mm in 3 hours from {mm[i][0]:%H:%M}.",
                        ),
                    }
                )
                break
    if drempels.get("hitte") and dagen:
        for d in dagen["data"].get("daily") or []:
            day = d.get("time") or ""
            if not (now.date().isoformat() <= day <= (now.date() + timedelta(days=1)).isoformat()):
                continue
            v = num(d.get("temperature_2m_max"))
            if v is not None and v > float(drempels["hitte_grens"]):
                end = datetime.fromisoformat(day).replace(hour=22, tzinfo=ZONE)
                out.append(
                    {
                        "soort": "hitte",
                        "datum": day,
                        "until": end.isoformat(),
                        "value": v,
                        "text": taal.tr(
                            f"Hitte: tot {v:.0f} °C op {_day_name(day, now)}. "
                            "Planten extra water geven.",
                            f"Heat: up to {v:.0f} °C {_day_name(day, now)}. "
                            "Give plants extra water.",
                        ),
                    }
                )
                break
    return out


DAGEN = ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _day_name(day: str, now: datetime) -> str:
    d = date.fromisoformat(day)
    if d == now.date():
        return taal.tr("vandaag", "today")
    if d == now.date() + timedelta(days=1):
        return taal.tr("morgen", "tomorrow")
    return (DAYS if taal.en() else DAGEN)[d.weekday()]


def slug(text: str) -> str:
    from app.weer.bron import _norm

    return re.sub(r"[^a-z0-9]+", "-", _norm(text)).strip("-")[:24] or "plek"


def problem_id(loc: dict[str, Any], soort: str, datum: str) -> str:
    """weer:<locatie>:<soort>:<startdatum> (§3)."""
    return f"weer:{slug(str(loc.get('name') or ''))}:{soort}:{datum}"
