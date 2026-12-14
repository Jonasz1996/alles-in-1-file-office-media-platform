"""De cache van de plugin weer (specificatie §6), in de tabel setting (geen migratie).

Sleutels (hooguit 64 tekens):
- `weer:c:<lat>,<lon>`: per locatie (afgerond op 2 decimalen) de blokken kort (nu + uur +
  kwartier), dagen en lucht, elk met het tijdstip van ophalen;
- `weer:alarm`: de waarschuwingen van MeteoAlarm (heel België), `weer:radar`: de index van
  RainViewer;
- `weer:h:<lat>,<lon>`: per dag graaddagen, zonuren, min/max en regen (voor Thuis → Verbruik);
- `weer:status`: per bron de laatste geslaagde verversing en de laatste fout (health);
- `weer:u:<gebruiker>`: de voorkeuren; `weer:meldingen`: de open problemen.

Elk proces houdt wat het las MEM_S seconden in het geheugen, zodat een pagina of de Start-tegel
nooit op de database (en zeker nooit op een bron) wacht.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Setting

MEM_S = 20.0
# Hoe vaak elk blok vers moet (§6)
EVERY = {
    "kort": timedelta(minutes=15),
    "dagen": timedelta(minutes=60),
    "lucht": timedelta(minutes=60),
    "alarm": timedelta(minutes=10),
    "radar": timedelta(minutes=10),
}
# Zo lang tonen we de laatste goede data als een bron faalt (met het tijdstip)
KEEP = timedelta(hours=24)
# Een locatie die niemand meer als standaard of favoriet heeft, valt na zoveel weg
FORGET = timedelta(hours=24)

_mem: dict[str, tuple[float, Any]] = {}


def loc_key(lat: float, lon: float) -> str:
    return f"{round(float(lat), 2):.2f},{round(float(lon), 2):.2f}"


def now() -> datetime:
    return datetime.now(UTC)


def parse(at: object) -> datetime | None:
    if not isinstance(at, str):
        return None
    try:
        d = datetime.fromisoformat(at)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def due(block: Any, kind: str, at: datetime | None = None) -> bool:
    """Moet dit blok opnieuw opgehaald worden? (Nooit opgehaald, of ouder dan EVERY.) Na een
    mislukte poging wachten we ook EVERY (geen storm van aanroepen naar een bron die plat ligt)."""
    if not isinstance(block, dict):
        return True
    last = max((d for d in (parse(block.get("at")), parse(block.get("tried"))) if d), default=None)
    return last is None or (at or now()) - last >= EVERY[kind]


def fresh(block: Any, at: datetime | None = None) -> bool:
    """Nog te tonen: hooguit KEEP oud."""
    got = parse(block.get("at")) if isinstance(block, dict) else None
    return got is not None and (at or now()) - got <= KEEP


async def get(session: AsyncSession, key: str, *, mem: bool = True) -> Any:
    hit = _mem.get(key)
    if mem and hit and time.monotonic() - hit[0] < MEM_S:
        return hit[1]
    row = await session.get(Setting, key, populate_existing=True)
    value = row.value if row is not None else None
    _mem[key] = (time.monotonic(), value)
    return value


async def put(session: AsyncSession, key: str, value: Any) -> None:
    row = await session.get(Setting, key)
    if row is None:
        session.add(Setting(key=key, value=value))
    else:
        row.value = value
    await session.commit()
    _mem[key] = (time.monotonic(), value)


async def drop(session: AsyncSession, key: str) -> None:
    row = await session.get(Setting, key)
    if row is not None:
        await session.delete(row)
        await session.commit()
    _mem.pop(key, None)


def forget_memory() -> None:
    _mem.clear()
