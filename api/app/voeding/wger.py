"""Het voedingsdeel van wger overnemen (REST-API v2, met de API-sleutel van de gebruiker).

- **plannen** (`/api/v2/nutritionplan/`): naam, doelen (kcal, eiwit, koolhydraten, vet, vezels),
  alleen bijhouden, start en einde;
- **maaltijden** (`/api/v2/meal/`, `/api/v2/mealitem/`) van elk plan;
- **dagboek** (`/api/v2/nutritiondiary/`): wat je at, met tijd en opmerking;
- **ingrediënten** (`/api/v2/ingredient/{id}/`): alleen die in een maaltijd of het dagboek
  staan, met de waarden per 100 g; een portie (`/api/v2/ingredientweightunit/{id}/`) wordt gram.

Opnieuw overnemen maakt niets dubbel (wger_id op plan en dagboek, source_id op ingrediënt).
`source` telt wat wger zelf heeft, om te vergelijken voor je wger uitzet.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FoodItem, FoodLog, FoodMeal, FoodMealItem, FoodPlan
from app.workouts import wger as w


@dataclass
class Summary:
    plans: int = 0
    meals: int = 0
    items: int = 0
    log: int = 0
    skipped: int = 0
    source: dict[str, int] = field(default_factory=dict)


class Ingredients:
    def __init__(self, session: AsyncSession, owner: uuid.UUID, api: w.Wger):
        self.session = session
        self.owner = owner
        self.api = api
        self.by_wger: dict[str, uuid.UUID] = {}
        self.by_code: dict[str, uuid.UUID] = {}
        self.units: dict[int, float | None] = {}
        self.created = 0

    async def load(self) -> None:
        for it in (
            await self.session.scalars(select(FoodItem).where(FoodItem.owner_id == self.owner))
        ).all():
            if it.source == "wger" and it.source_id:
                self.by_wger[it.source_id] = it.id
            if it.barcode:
                self.by_code.setdefault(it.barcode, it.id)

    async def get(self, iid: int) -> uuid.UUID | None:
        key = str(iid)
        if key in self.by_wger:
            return self.by_wger[key]
        try:
            info = await self.api.get(f"/api/v2/ingredient/{iid}/")
        except w.NotThere:
            return None
        if not isinstance(info, dict):
            return None
        code = str(info.get("code") or "")[:32]
        if code and code in self.by_code:
            self.by_wger[key] = self.by_code[code]
            return self.by_code[code]
        sodium = w.num(info.get("sodium"))
        it = FoodItem(
            owner_id=self.owner,
            name=(str(info.get("name") or "") or f"wger-ingrediënt {iid}")[:200],
            brand=str(info.get("brand") or "")[:120],
            barcode=code,
            kcal=w.num(info.get("energy")) or 0.0,
            protein=w.num(info.get("protein")) or 0.0,
            carbs=w.num(info.get("carbohydrates")) or 0.0,
            sugar=w.num(info.get("carbohydrates_sugar")),
            fat=w.num(info.get("fat")) or 0.0,
            sat_fat=w.num(info.get("fat_saturated")),
            fiber=w.num(info.get("fiber")),
            salt=round(sodium * 2.5, 3) if sodium is not None else None,
            unit_name="",
            unit_g=None,
            source="wger",
            source_id=key,
            favorite=False,
        )
        self.session.add(it)
        await self.session.flush()
        self.created += 1
        self.by_wger[key] = it.id
        if code:
            self.by_code[code] = it.id
        return it.id

    async def grams(self, amount: Any, unit: Any) -> float | None:
        a = w.num(amount)
        if a is None:
            return None
        if not isinstance(unit, int):
            return a
        if unit not in self.units:
            try:
                u = await self.api.get(f"/api/v2/ingredientweightunit/{unit}/")
            except w.NotThere:
                u = None
            g = w.num(u.get("gram")) if isinstance(u, dict) else None
            n = w.num(u.get("amount")) if isinstance(u, dict) else None
            self.units[unit] = g * (n or 1) if g else None
        per = self.units[unit]
        return round(a * per, 1) if per else None


async def take_over(
    session: AsyncSession, owner: uuid.UUID, base: str, key: str, tz: ZoneInfo
) -> Summary:
    if not key.strip():
        raise w.WgerError("geen API-sleutel")
    out = Summary()
    async with httpx.AsyncClient(transport=w.transport()) as client:
        api = w.Wger(client, base, key.strip())
        try:
            plans = await api.pages("/api/v2/nutritionplan/")
        except w.NotThere as exc:
            raise w.WgerError("deze wger heeft geen voeding") from exc
        meals = await _pages(api, "/api/v2/meal/")
        mitems = await _pages(api, "/api/v2/mealitem/")
        diary = await _pages(api, "/api/v2/nutritiondiary/")
        out.source = {"plans": len(plans), "meals": len(meals), "log": len(diary)}
        ing = Ingredients(session, owner, api)
        await ing.load()

        mine = {
            p.wger_id: p
            for p in (
                await session.scalars(select(FoodPlan).where(FoodPlan.owner_id == owner))
            ).all()
            if p.wger_id is not None
        }
        plan_ids: dict[int, uuid.UUID] = {}
        for p in plans:
            pid = p.get("id")
            if not isinstance(pid, int):
                continue
            plan = mine.get(pid)
            if plan is None:
                plan = FoodPlan(owner_id=owner, wger_id=pid, name="")
                session.add(plan)
            plan.name = (str(p.get("description") or "") or f"Plan {pid}")[:120]
            plan.goal_kcal = w.num(p.get("goal_energy"))
            plan.goal_protein = w.num(p.get("goal_protein"))
            plan.goal_carbs = w.num(p.get("goal_carbohydrates"))
            plan.goal_fat = w.num(p.get("goal_fat"))
            plan.goal_fiber = w.num(p.get("goal_fiber"))
            plan.only_log = bool(p.get("only_logging"))
            plan.start = w.parse_day(p.get("start")) or w.parse_day(p.get("creation_date"))
            plan.end = w.parse_day(p.get("end"))
            await session.flush()
            await session.execute(delete(FoodMeal).where(FoodMeal.plan_id == plan.id))
            plan_ids[pid] = plan.id
            out.plans += 1

        meal_ids: dict[int, uuid.UUID] = {}
        meal_names: dict[int, str] = {}
        for m in sorted(meals, key=lambda m: (m.get("order") or 0, m.get("id") or 0)):
            plan_id = plan_ids.get(m.get("plan"))
            mid = m.get("id")
            if plan_id is None or not isinstance(mid, int):
                continue
            t = str(m.get("time") or "")[:5]
            name = (str(m.get("name") or "") or t or f"Maaltijd {mid}")[:60]
            fm = FoodMeal(plan_id=plan_id, name=name, time=t, position=int(m.get("order") or 0))
            session.add(fm)
            await session.flush()
            meal_ids[mid] = fm.id
            meal_names[mid] = name
            out.meals += 1
        for pos, mi in enumerate(mitems):
            meal_id = meal_ids.get(mi.get("meal"))
            if meal_id is None or not isinstance(mi.get("ingredient"), int):
                continue
            item = await ing.get(mi["ingredient"])
            grams = await ing.grams(mi.get("amount"), mi.get("weight_unit"))
            if item is None or grams is None:
                out.skipped += 1
                continue
            session.add(FoodMealItem(meal_id=meal_id, item_id=item, grams=grams, position=pos))

        known = set(
            (
                await session.scalars(
                    select(FoodLog.wger_id).where(
                        FoodLog.owner_id == owner, FoodLog.wger_id.is_not(None)
                    )
                )
            ).all()
        )
        for d in diary:
            did = d.get("id")
            if not isinstance(did, int) or not isinstance(d.get("ingredient"), int):
                out.skipped += 1
                continue
            if did in known:
                out.log += 1
                continue
            at = w.parse_dt(d.get("datetime"), tz)
            item = await ing.get(d["ingredient"])
            grams = await ing.grams(d.get("amount"), d.get("weight_unit"))
            if at is None or item is None or grams is None:
                out.skipped += 1
                continue
            local: datetime = at.astimezone(tz)
            session.add(
                FoodLog(
                    owner_id=owner,
                    day=local.date(),
                    time=local.strftime("%H:%M"),
                    meal=meal_names.get(d.get("meal"), ""),
                    item_id=item,
                    grams=grams,
                    note=str(d.get("comment") or "")[:200],
                    wger_id=did,
                )
            )
            out.log += 1
        out.items = ing.created
    await session.commit()
    return out


async def _pages(api: w.Wger, path: str) -> list[dict[str, Any]]:
    try:
        return await api.pages(path)
    except w.NotThere:
        return []
