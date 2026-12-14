"""De eenmalige setup-code voor de eerste beheerder (installatietest 14/12).

Vroeger werd wie de pagina als eerste opende de beheerder. Op een installatie die al van buiten
bereikbaar is, kan dat iemand anders zijn. Nu vraagt POST /api/v1/auth/setup ook een code die
alleen wie de server beheert kan zien:

- de app maakt hem bij de start als er nog geen enkel account is, bewaart hem in de tabel setting
  (sleutel setup_code; een cluster deelt hem zo over alle nodes) en zet hem in het log;
- install.sh toont hem aan het eind (`python -m app.cli setup-code`);
- na een gelukte setup verdwijnt hij.

PLATFORM_SETUP_CODE zet hem vast (dan geldt die waarde), of uit met "uit"/"off" (alleen voor
tests en scripts die zelf een lege installatie opzetten). Lokaal inloggen blijft zoals het was;
SSO is alleen een aanvulling en maakt nooit een eerste beheerder.
"""

from __future__ import annotations

import hmac
import logging
import secrets

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db import get_engine
from app.models import Setting, User

log = logging.getLogger("platform.setup")
KEY = "setup_code"
OFF = ("uit", "off", "false", "0")
# Zonder 0/O en 1/I/L: overtypen uit een console moet lukken
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def disabled(settings: Settings) -> bool:
    return settings.setup_code.strip().lower() in OFF


def new_code() -> str:
    raw = "".join(secrets.choice(ALPHABET) for _ in range(12))
    return f"{raw[0:4]}-{raw[4:8]}-{raw[8:12]}"


def normalize(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


async def _users(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count()).select_from(User)) or 0)


async def current(session: AsyncSession, settings: Settings, *, create: bool = True) -> str | None:
    """De geldige code, of None als er geen nodig is (al een account, of uitgezet). Maakt hem
    zo nodig aan (twee processen tegelijk: de tweede leest die van de eerste)."""
    if disabled(settings) or await _users(session):
        return None
    fixed = settings.setup_code.strip()
    if fixed:
        return fixed
    row = await session.get(Setting, KEY)
    if row is not None and isinstance(row.value, dict) and row.value.get("code"):
        return str(row.value["code"])
    if not create:
        return None
    code = new_code()
    session.add(Setting(key=KEY, value={"code": code}))
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        row = await session.get(Setting, KEY)
        return str(row.value["code"]) if row is not None else None
    return code


async def check(session: AsyncSession, settings: Settings, given: str | None) -> bool:
    if disabled(settings):
        return True
    want = await current(session, settings)
    if want is None:
        return True
    return hmac.compare_digest(normalize(given or ""), normalize(want))


async def forget(session: AsyncSession) -> None:
    """Na de eerste beheerder: de code is op (in dezelfde transactie als het account)."""
    await session.execute(delete(Setting).where(Setting.key == KEY))


async def announce(settings: Settings) -> str | None:
    """Bij de start: de code maken en in het log zetten, als er nog niemand is."""
    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        code = await current(session, settings)
    if code:
        log.warning(
            "Nog geen beheerder. Setup-code / setup code: %s  (open de site en vul hem in bij"
            " het aanmaken van de beheerder / enter it when creating the admin account)",
            code,
        )
    elif disabled(settings):
        log.warning("PLATFORM_SETUP_CODE=uit: de eerste bezoeker wordt beheerder (alleen tests)")
    return code
