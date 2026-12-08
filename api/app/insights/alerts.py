"""Monitoring in Inzichten: drempels op de metingen van het systeem, met een melding bij de
beheerders (het belletje, app.notify kind "insight").

Een regel zegt: metriek, hoe (gemiddelde, hoogste of laagste waarde), over hoeveel minuten, en
boven (>) of onder (<) welke drempel. De meter (app/insights/meter.py) toetst de regels elke
minuut, op één node tegelijk (in zijn singleton-deel), per node apart: "Geheugen > 95 % op
jbogaertmedia2". Een melding komt bij het overschrijden en nog eens als het weer normaal is,
niet elke minuut. Weer normaal is pas MARGIN (10 %) voorbij de drempel: een waarde die rond de
grens schommelt (mislukte taken 19, 21, 19 bij drempel 20) gaf anders telkens een paar
meldingen (testronde 8-12: twee keer "is weer normaal (19)").

De regels staan in de tabel setting (sleutel `inzichten:regels`; zonder rij de standaardregels),
wat nu overschreden is onder `inzichten:alarm`. Geen migratie nodig.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import notify
from app.insights.sources import SYSTEM_METRICS
from app.models import InsightSample, Setting, User

RULES_KEY = "inzichten:regels"
STATE_KEY = "inzichten:alarm"
LINK = "/inzichten/std-systeem"
MAX_RULES = 30


class Rule(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=100)
    metric: str
    how: Literal["avg", "max", "min"] = "avg"
    op: Literal[">", "<"] = ">"
    threshold: float
    minutes: int = Field(default=10, ge=1, le=24 * 60)
    enabled: bool = True

    @field_validator("metric")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in SYSTEM_METRICS:
            raise ValueError(f"onbekende meting: {v}")
        return v


DEFAULT_RULES: tuple[Rule, ...] = (
    Rule(
        id="mem", name="Geheugen bijna vol", metric="mem_pct", how="avg", threshold=95, minutes=10
    ),
    Rule(
        id="cpu", name="Processor lang vol", metric="cpu_pct", how="avg", threshold=95, minutes=30
    ),
    Rule(
        id="queue",
        name="Wachtrij loopt vol",
        metric="jobs_queued",
        how="min",
        threshold=500,
        minutes=30,
    ),  # fmt: skip
    Rule(
        id="failed",
        name="Veel mislukte taken",
        metric="jobs_failed",
        how="max",
        threshold=20,
        minutes=5,
    ),  # fmt: skip
    # De datadisk heeft al een eigen melding (app.notify.disk, één keer per dag): standaard uit
    Rule(
        id="disk",
        name="Schijf bijna vol",
        metric="disk_pct",
        how="min",
        threshold=90,
        minutes=10,
        enabled=False,
    ),  # fmt: skip
)

_AGG = {"avg": func.avg, "max": func.max, "min": func.min}
MARGIN = 0.1


class Firing(BaseModel):
    rule: str
    name: str
    metric: str
    node: str
    value: float
    since: datetime


async def rules(session: AsyncSession) -> list[Rule]:
    row = await session.get(Setting, RULES_KEY)
    if row is None or not isinstance(row.value, dict):
        return list(DEFAULT_RULES)
    found: list[Rule] = []
    for raw in row.value.get("rules", []):
        try:
            found.append(Rule.model_validate(raw))
        except ValueError:
            continue  # een meting die er niet meer is: overslaan
    return found


async def save_rules(session: AsyncSession, new: list[Rule]) -> None:
    value = {"rules": [r.model_dump() for r in new]}
    row = await session.get(Setting, RULES_KEY)
    if row is None:
        session.add(Setting(key=RULES_KEY, value=value))
    else:
        row.value = value
    # Regels die weg of uit zijn, zijn ook niet meer overschreden
    state = await _state(session)
    keep = {r.id for r in new if r.enabled}
    await _store_state(session, {k: v for k, v in state.items() if k.split("|", 1)[0] in keep})


async def _state(session: AsyncSession) -> dict[str, dict[str, Any]]:
    row = await session.get(Setting, STATE_KEY)
    return (
        {k: dict(v) for k, v in row.value.items()}
        if row is not None and isinstance(row.value, dict)
        else {}
    )


async def _store_state(session: AsyncSession, state: dict[str, dict[str, Any]]) -> None:
    row = await session.get(Setting, STATE_KEY)
    if row is None:
        session.add(Setting(key=STATE_KEY, value=state))
    elif row.value != state:
        row.value = state


async def firing(session: AsyncSession) -> list[Firing]:
    named = {r.id: r for r in await rules(session)}
    out = []
    for key, v in (await _state(session)).items():
        rule_id, _, node = key.partition("|")
        if rule_id in named:
            rule = named[rule_id]
            out.append(
                Firing(
                    rule=rule_id,
                    name=rule.name,
                    metric=rule.metric,
                    node=node,
                    value=v["value"],
                    since=datetime.fromisoformat(v["since"]),
                )
            )
    return sorted(out, key=lambda f: f.since)


def _over(rule: Rule, value: float) -> bool:
    return value > rule.threshold if rule.op == ">" else value < rule.threshold


def _normal(rule: Rule, value: float) -> bool:
    """Weer normaal: MARGIN voorbij de drempel, niet net eronder (geen aan-uit rond de grens)."""
    margin = abs(rule.threshold) * MARGIN
    return value <= rule.threshold - margin if rule.op == ">" else value >= rule.threshold + margin


def text_of(metric: str, value: float) -> str:
    unit = SYSTEM_METRICS[metric][2]
    if unit == "pct":
        return f"{value:.0f}%"
    if unit == "bytes":
        for suffix in ("B", "KB", "MB", "GB", "TB"):
            if value < 1024 or suffix == "TB":
                return f"{value:.1f} {suffix}" if suffix != "B" else f"{value:.0f} B"
            value /= 1024
    return f"{value:g}" if value == int(value) else f"{value:.1f}"


async def evaluate(session: AsyncSession, now: datetime | None = None) -> list[Firing]:
    """Toets elke regel die aan staat; meld wat nieuw overschreden of weer normaal is. Geeft wat
    nu overschreden is. Commit de sessie vóór de meldingen: notify.add schrijft in een eigen
    sessie, en op SQLite mag er maar één tegelijk schrijven."""
    now = now or datetime.now(UTC)
    active = [r for r in await rules(session) if r.enabled]
    before = await _state(session)
    after: dict[str, dict[str, Any]] = {}
    changes: list[tuple[Rule, str, float, str]] = []
    for rule in active:
        since = now - timedelta(minutes=rule.minutes)
        stmt = (
            select(InsightSample.node, _AGG[rule.how](InsightSample.value), func.count())
            .where(
                InsightSample.res == "m",
                InsightSample.metric == rule.metric,
                InsightSample.at >= since,
            )
            .group_by(InsightSample.node)
        )
        for node, value, count in (await session.execute(stmt)).all():
            key = f"{rule.id}|{node}"
            # Te weinig punten (net gestart): niets beslissen, de vorige stand houden
            if count < min(3, rule.minutes):
                if key in before:
                    after[key] = dict(before[key])
                continue
            value = float(value or 0)
            if _over(rule, value):
                old = before.get(key)
                after[key] = {"since": old["since"] if old else now.isoformat(), "value": value}
                if key not in before:
                    changes.append((rule, node, value, "firing"))
            elif key in before and not _normal(rule, value):
                after[key] = dict(before[key])  # tussen drempel en marge: blijft overschreden
            elif key in before:
                changes.append((rule, node, value, "resolved"))
    # Een node zonder metingen meer (weg uit het cluster): stil laten verdwijnen
    await _store_state(session, after)
    await session.commit()
    if changes:
        admins = list(
            (await session.scalars(
                select(User.id).where(User.role == "admin", User.disabled_at.is_(None))
            )).all()
        )  # fmt: skip
        for rule, node, value, state in changes:
            params = {
                "name": rule.name,
                "node": node if node != "*" else "",
                "value": text_of(rule.metric, value),
                "state": state,
            }
            await notify.add(session, admins, "insight", params, LINK)
    return await firing(session)
