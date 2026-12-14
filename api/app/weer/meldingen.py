"""Meldingen van de plugin weer (specificatie §3, docs/meldingen.md).

Elke waarschuwing of eigen drempel is een probleem met een vaste ID
`weer:<locatie>:<soort>:<startdatum>`: één melding bij het begin, een update als de kleur wisselt,
en "Opgelost" als ze voorbij is (of al een uur niet meer voorspeld wordt). Via notify.add komt
het in het belletje (en de pushmeldingen van wie dat aanzette); de haak van ntfy-media zet het
op het centrale kanaal `media` met dezelfde ID (ntfy_media.message_of, soort "weer").

Prioriteiten: rood 5, oranje 4, geel 3, eigen drempels 3, ochtendsamenvatting 2. Een storing
van een bron is geen weermelding.

Wie: elke gebruiker die Weer-voorkeuren bewaarde (met meldingen aan), en de beheerders (met de
standaard van de plugin tot ze zelf iets kiezen). De staat staat in setting `weer:meldingen`.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import notify
from app.weer import bron as B
from app.weer import cache, dienst, regels, taal

log = logging.getLogger("platform.weer")

GONE_AFTER = timedelta(hours=1)
SOORT_EN = {"vorst": "frost", "storm": "storm", "regen": "rain", "hitte": "heat"}


def _soort(soort: str) -> str:
    return taal.tr(soort, SOORT_EN.get(soort, soort))


LINK = "/weer"


def wanted(
    alarm: Any, entry: Any, loc: dict[str, Any], p: dict[str, Any], now: datetime
) -> dict[str, dict[str, Any]]:
    """De problemen die nu open horen te zijn voor één gebruiker: id → beschrijving, met titel en
    tekst in het Nederlands en het Engels (title_en, text_en: één melding gaat naar gebruikers van
    beide talen; de web-app en notify_text kiezen)."""
    nl, en = taal.both(lambda: _wanted(alarm, entry, loc, p, now))
    for pid, item in nl.items():
        other = en.get(pid) or {}
        item["title_en"] = other.get("title") or item["title"]
        item["text_en"] = other.get("text") or item["text"]
    return nl


def _wanted(
    alarm: Any, entry: Any, loc: dict[str, Any], p: dict[str, Any], now: datetime
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if p.get("waarschuwingen", True):
        for w in regels.active_warnings(alarm, str(loc.get("province") or ""), now):
            onset = regels.t_local(w.get("onset")) or now
            pid = regels.problem_id(loc, w.get("kind") or "weer", onset.date().isoformat())
            kleur = (B.LEVEL_EN if taal.en() else B.LEVEL_NL).get(w["level"], w["level"])
            types = B.TYPE_EN if taal.en() else B.TYPE_NL
            soort = types.get(w.get("kind") or "", w.get("kind") or taal.tr("weer", "weather"))
            old = out.get(pid)
            if old and regels.LEVEL_RANK.get(old["level"], 0) >= regels.LEVEL_RANK.get(
                w["level"], 0
            ):
                continue
            out[pid] = {
                "level": w["level"],
                "prio": regels.LEVEL_PRIO.get(w["level"], 3),
                "kind": w.get("kind") or "weer",
                "title": taal.tr(
                    f"Code {kleur} voor {soort} in {loc.get('province') or loc['name']}",
                    f"Code {kleur} for {soort} in {loc.get('province') or loc['name']}",
                ),
                "text": ((lw := regels._lang(w)).get("headline") or lw.get("event") or "")[:300],
                "until": w.get("expires"),
                "location": loc["name"],
            }
    for th in regels.thresholds(entry, p["drempels"], now):
        pid = regels.problem_id(loc, th["soort"], th["datum"])
        out.setdefault(
            pid,
            {
                "level": "drempel",
                "prio": 3,
                "kind": th["soort"],
                "title": f"{_soort(th['soort']).capitalize()} in {loc['name']}",
                "text": th["text"],
                "until": th["until"],
                "location": loc["name"],
            },
        )
    return out


async def recipients(
    session: AsyncSession, users: dict[uuid.UUID, dict[str, Any]], opts: dict[str, Any]
) -> dict[uuid.UUID, dict[str, Any]]:
    from app.models import User

    out = {uid: p for uid, p in users.items() if p.get("meldingen")}
    admins = (
        (
            await session.execute(
                select(User.id).where(User.role == "admin", User.disabled_at.is_(None))
            )
        )
        .scalars()
        .all()
    )
    for uid in admins:
        if uid not in users and opts.get("meldingen", True):
            out[uid] = dienst.clean_prefs({}, opts)
    return out


def _params(state: str, pid: str, item: dict[str, Any]) -> dict[str, Any]:
    return {
        "state": state,
        "id": pid,
        "level": item.get("level"),
        "prio": item.get("prio"),
        "kind": item.get("kind"),
        "title": item.get("title"),
        "text": item.get("text"),
        "title_en": item.get("title_en"),
        "text_en": item.get("text_en"),
        "location": item.get("location"),
    }


async def run(
    session: AsyncSession,
    users: dict[uuid.UUID, dict[str, Any]],
    opts: dict[str, Any],
    now: datetime | None = None,
) -> None:
    now = now or regels.local_now()
    if not opts.get("meldingen", True):
        return
    who = await recipients(session, users, opts)
    alarm = await dienst.read_alarm(session)
    active: dict[str, dict[str, Any]] = {}
    for uid, p in who.items():
        loc = p["default"]
        entry = await dienst.read_entry(session, loc)
        for pid, item in wanted(alarm, entry, loc, p, now).items():
            row = active.setdefault(pid, {**item, "users": set()})
            row["users"].add(str(uid))
    raw = await cache.get(session, dienst.STATE_KEY, mem=False)
    state: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    changed = False
    for pid, item in active.items():
        users_now = item.pop("users")
        old = state.get(pid)
        if old is None:
            await notify.add(
                session, [uuid.UUID(u) for u in users_now], "weer", _params("open", pid, item), LINK
            )
            state[pid] = {**item, "users": sorted(users_now)}
            changed = True
            continue
        known = set(old.get("users") or [])
        if old.get("level") != item["level"]:
            await notify.add(
                session,
                [uuid.UUID(u) for u in known | users_now],
                "weer",
                _params("update", pid, item),
                LINK,
            )
        elif users_now - known:
            await notify.add(
                session,
                [uuid.UUID(u) for u in users_now - known],
                "weer",
                _params("open", pid, item),
                LINK,
            )
        new = {**item, "users": sorted(known | users_now)}
        if new != old:
            state[pid] = new
            changed = True
    for pid, old in list(state.items()):
        if pid in active:
            continue
        until = regels.t_local(old.get("until"))
        missing = cache.parse(old.get("missing_since"))
        if (until is not None and until <= now) or (
            missing is not None and cache.now() - missing >= GONE_AFTER
        ):
            await notify.add(
                session,
                [uuid.UUID(u) for u in old.get("users") or []],
                "weer",
                _params("resolved", pid, old),
                LINK,
            )
            state.pop(pid)
            changed = True
        elif missing is None:
            state[pid] = {**old, "missing_since": cache.now().isoformat()}
            changed = True
    if changed:
        await cache.put(session, dienst.STATE_KEY, state)
    await morning(session, who, alarm, now)


def morning_text(
    summary: dict[str, Any], forecast_day: dict[str, Any] | None, tips: list[dict[str, Any]]
) -> str:
    parts = []
    if forecast_day:
        lo, hi = forecast_day.get("min"), forecast_day.get("max")
        if lo is not None and hi is not None:
            parts.append(
                taal.tr(
                    f"Vandaag {lo:.0f} tot {hi:.0f} °C, {forecast_day.get('text')}",
                    f"Today {lo:.0f} to {hi:.0f} °C, {forecast_day.get('text')}",
                )
            )
        if forecast_day.get("pop") is not None and forecast_day["pop"] >= 30:
            mm = forecast_day.get("mm") or 0
            parts.append(
                taal.tr(
                    f"{forecast_day['pop']:.0f} % kans op neerslag ({mm:.1f} mm)",
                    f"{forecast_day['pop']:.0f} % chance of precipitation ({mm:.1f} mm)",
                )
            )
    if summary.get("rain"):
        parts.append(summary["rain"])
    if summary.get("warning"):
        w = summary["warning"]
        level = (B.LEVEL_EN if taal.en() else B.LEVEL_NL).get(w["level"], w["level"])
        parts.append(f"Code {level}: {w.get('headline') or ''}".strip())
    parts += [t["text"] for t in tips]
    return ". ".join(p.rstrip(".") for p in parts if p) + ("." if parts else "")


async def morning(
    session: AsyncSession, who: dict[uuid.UUID, dict[str, Any]], alarm: Any, now: datetime
) -> None:
    """De ochtendsamenvatting (optioneel, standaard uit; prioriteit 2) en de adviezen van Thuis
    die op een tijdstip horen (storm de avond voor een ophaling: om 18 uur, prioriteit 3)."""
    from app.weer import thuis

    raw = await cache.get(session, dienst.OCHTEND_KEY, mem=False)
    sent: dict[str, Any] = dict(raw) if isinstance(raw, dict) else {}
    today = now.date().isoformat()
    changed = False
    for uid, p in who.items():
        loc = p["default"]
        mine = dict(sent.get(str(uid)) or {})
        entry = None
        if p.get("ochtend") and now.hour == p["ochtend_uur"] and mine.get("ochtend") != today:
            entry = await dienst.read_entry(session, loc)
            texts = []
            for lang in ("nl", "en"):
                with taal.use(lang):
                    fc = regels.forecast(loc, entry, alarm, "", now)
                    if not fc.get("available"):
                        break
                    tips = (
                        await thuis.advice(session, uid, entry, p["drempels"], now)
                        if p.get("thuis")
                        else []
                    )
                    day = next(iter(fc.get("daily") or []), None)
                    texts.append(
                        morning_text(fc, day, [t for t in tips if t["soort"] != "afval-storm"])
                    )
            if len(texts) == 2:
                text, text_en = texts
                await notify.add(
                    session,
                    [uid],
                    "weer",
                    {
                        "state": "ochtend",
                        "id": f"weer:ochtend:{today}",
                        "prio": 2,
                        "title": f"Weer in {loc['name']}",
                        "text": text[:600],
                        "title_en": f"Weather in {loc['name']}",
                        "text_en": text_en[:600],
                        "location": loc["name"],
                    },
                    LINK,
                )
                mine["ochtend"] = today
                changed = True
        if p.get("thuis") and now.hour == 18 and mine.get("avond") != today:
            entry = entry if entry is not None else await dienst.read_entry(session, loc)
            tips = [
                t
                for t in await thuis.advice(session, uid, entry, p["drempels"], now)
                if t["soort"] == "afval-storm"
            ]
            with taal.use("en"):
                tips_en = [
                    t
                    for t in await thuis.advice(session, uid, entry, p["drempels"], now)
                    if t["soort"] == "afval-storm"
                ]
            for tip, tip_en in zip(tips, tips_en, strict=False):
                await notify.add(
                    session,
                    [uid],
                    "weer",
                    {
                        "state": "advies",
                        "id": f"weer:{regels.slug(loc['name'])}:afval:{today}",
                        "prio": 3,
                        "kind": "afval",
                        "title": "Container vastzetten",
                        "text": tip["text"],
                        "title_en": "Secure the bin",
                        "text_en": tip_en["text"],
                        "location": loc["name"],
                    },
                    tip["link"],
                )
            mine["avond"] = today
            changed = True
        if mine != (sent.get(str(uid)) or {}):
            sent[str(uid)] = mine
    if changed:
        await cache.put(session, dienst.OCHTEND_KEY, sent)
