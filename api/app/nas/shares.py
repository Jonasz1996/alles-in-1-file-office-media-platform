"""NAS-shares (plugin nas-shares, 7-12, docs/nas-protocollen.md "Shares"): één map als eigen share
in SMB (`\\\\<server>\\<naam>`) en NFS (`<server>:/<naam>`), in plaats van (of naast) de hele
boom. Een share is een map van de eigenaar; wie de map in de app mag zien (deling) en NAS-rechten
heeft, kan de share ook koppelen. Het recht (lezen of schrijven) blijft dat van Beheer → NAS.

Opslag: setting "nas_shares" = {"shares": [{"id", "name", "node_id", "owner_id", "created_at",
"expires_at"?, "read_only"?, "allowed_ips"?}]}. Geen migratie.

Geavanceerd (13-12): een vervaldatum (daarna geeft SMB/NFS de share niet meer), alleen lezen (ook
voor wie schrijfrecht heeft; via NFS alleen te koppelen door wie alleen leesrecht heeft) en de
IP-adressen of netwerken die mogen koppelen. Een maximum aantal downloads via de NAS gaat met
een overdracht (app/overdracht_nas.py).

Plugin-optie "only_shares": de hele boom (SMB "platform", NFS "/") niet meer aanbieden, alleen
de shares.
"""

from __future__ import annotations

import ipaddress
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app import plugins
from app.models import Setting

KEY = "nas_shares"
MAX_SHARES = 200
# Een naam die SMB, NFS en een URL zonder omwegen aanvaarden
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")
RESERVED = {"ipc$", "platform", "admin$", "c$", "print$"}


class ShareError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def load(session: AsyncSession) -> list[dict[str, Any]]:
    row = await session.get(Setting, KEY, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    shares = value.get("shares")
    return [dict(s) for s in shares if isinstance(s, dict)] if isinstance(shares, list) else []


async def _store(session: AsyncSession, shares: list[dict[str, Any]]) -> None:
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value={"shares": shares}))
    else:
        row.value = {"shares": shares}
    await session.commit()


def slug(name: str) -> str:
    """Een voorstel voor de naam van een share uit de naam van de map ("Mijn films" →
    Mijn-films)."""
    out = re.sub(r"[^A-Za-z0-9_.-]+", "-", name.strip()).strip("-.")
    return (out or "share")[:63]


def by_name(shares: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    low = name.casefold()
    return next((s for s in shares if str(s.get("name", "")).casefold() == low), None)


async def add(
    session: AsyncSession, owner_id: uuid.UUID, node_id: uuid.UUID, name: str
) -> dict[str, Any]:
    shares = await load(session)
    if not NAME.match(name) or name.casefold() in RESERVED:
        raise ShareError("nas_share_name")
    if len(shares) >= MAX_SHARES:
        raise ShareError("nas_share_limit")
    existing = by_name(shares, name)
    if existing is not None:
        raise ShareError("nas_share_exists")
    share = {
        "id": uuid.uuid4().hex,
        "name": name,
        "node_id": str(node_id),
        "owner_id": str(owner_id),
        "created_at": datetime.now(UTC).isoformat(),
    }
    await _store(session, [*shares, share])
    return share


async def change(
    session: AsyncSession, share_id: str, user_id: uuid.UUID, admin: bool, values: dict[str, Any]
) -> dict[str, Any]:
    """Vervaldatum, alleen lezen en IP-adressen van een share aanpassen (alleen wat in values
    staat)."""
    shares = await load(session)
    found = next((s for s in shares if s.get("id") == share_id), None)
    if found is None or (found.get("owner_id") != str(user_id) and not admin):
        raise ShareError("nas_share_not_found")
    for key in ("expires_at", "read_only", "allowed_ips"):
        if key in values:
            found[key] = values[key]
    await _store(session, shares)
    return found


def clean_networks(text: str) -> str:
    """De IP-adressen of netwerken, één per regel; ongeldig: ShareError("nas_share_ips")."""
    out = []
    for part in re.split(r"[\s,;]+", text or ""):
        if not part:
            continue
        try:
            out.append(str(ipaddress.ip_network(part, strict=False)))
        except ValueError:
            raise ShareError("nas_share_ips") from None
    return "\n".join(out)


def expired(share: dict[str, Any], now: datetime | None = None) -> bool:
    raw = share.get("expires_at")
    if not raw:
        return False
    try:
        when = datetime.fromisoformat(str(raw))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when <= (now or datetime.now(UTC))


def ip_ok(share: dict[str, Any], ip: str) -> bool:
    text = str(share.get("allowed_ips") or "").strip()
    if not text:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    for part in text.split():
        try:
            if addr in ipaddress.ip_network(part, strict=False):
                return True
        except ValueError:
            continue
    return False


def usable(share: dict[str, Any], ip: str) -> bool:
    """Niet verlopen, en dit adres mag (geen lijst = iedereen). ip "" = niet controleren."""
    return not expired(share) and (not ip or ip_ok(share, ip))


async def remove(session: AsyncSession, share_id: str, user_id: uuid.UUID, admin: bool) -> None:
    shares = await load(session)
    found = next((s for s in shares if s.get("id") == share_id), None)
    if found is None or (found.get("owner_id") != str(user_id) and not admin):
        raise ShareError("nas_share_not_found")
    await _store(session, [s for s in shares if s is not found])


def only_shares(state: dict[str, dict[str, Any]] | None = None) -> bool:
    """Plugin aan en optie "Alleen shares": de hele boom niet aanbieden."""
    state = state if state is not None else plugins.current()
    if not plugins.is_on(state, "nas-shares"):
        return False
    return bool(plugins.options_of(state, "nas-shares").get("only_shares"))


def active(state: dict[str, dict[str, Any]] | None = None) -> bool:
    state = state if state is not None else plugins.current()
    return plugins.is_on(state, "nas-shares")
