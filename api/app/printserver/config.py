"""De printers en wie erop mag printen (Beheer → Printers), in setting "printserver".

Het platform is de bron: CUPS krijgt zijn wachtrijen hieruit (`serve.reconcile`), ook na een
failover naar een node waar CUPS nog niets weet. Geen migratie: een kleine JSON.

Per printer:
- `name`: de naam van de wachtrij (ook de SMB-share en de LPD-wachtrij): letters, cijfers, - en _
- `info`, `location`: wat toestellen tonen
- `uri`: het apparaat (ipp://, ipps://, socket://IP:9100, lpd://IP/wachtrij, smb://…, http(s)://)
- `driver`: "everywhere" (zonder driver: IPP Everywhere/AirPrint), "ppd:<naam uit de lijst>",
  "upload:<sha256>" (een eigen PPD), "generic-ps", "generic-pcl" of "raw" (de client stuurt al
  het juiste formaat)
- protocollen: `ipp` (ook AirPrint en Mopria), `lpd`, `raw_port` (9100-9109 of null), `smb`
- `announce`: aankondigen in het netwerk (mDNS/Bonjour), zodat telefoons hem vanzelf zien
- `access`: "lan" (iedereen in het LAN, zonder login), "users" (iedereen met een account) of
  "chosen" (alleen `users` en `groups`); beheerders mogen altijd
- `defaults`: papier (`media`), dubbelzijdig (`sides`) en kleur (`color`)
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import GroupMember, Setting, User

KEY = "printserver"
RAW_PORTS = range(9100, 9110)
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Geen dnssd:// (dat vraagt avahi in de container): Zoeken in het netwerk geeft een IP-adres
URI_SCHEMES = ("ipp", "ipps", "http", "https", "socket", "lpd", "smb")
DRIVERS = ("everywhere", "generic-ps", "generic-pcl", "raw")
MEDIA = (
    "iso_a4_210x297mm",
    "na_letter_8.5x11in",
    "iso_a5_148x210mm",
    "iso_a3_297x420mm",
    "na_legal_8.5x14in",
)
SIDES = ("one-sided", "two-sided-long-edge", "two-sided-short-edge")
COLOR = ("auto", "color", "monochrome")

Access = Literal["lan", "users", "chosen"]


class Defaults(BaseModel):
    media: str = "iso_a4_210x297mm"
    sides: str = "one-sided"
    color: str = "auto"

    @field_validator("media")
    @classmethod
    def _media(cls, v: str) -> str:
        if v not in MEDIA:
            raise ValueError("onbekend papierformaat")
        return v

    @field_validator("sides")
    @classmethod
    def _sides(cls, v: str) -> str:
        if v not in SIDES:
            raise ValueError("onbekend: sides")
        return v

    @field_validator("color")
    @classmethod
    def _color(cls, v: str) -> str:
        if v not in COLOR:
            raise ValueError("onbekend: color")
        return v


class Printer(BaseModel):
    name: str
    info: str = ""
    location: str = ""
    uri: str
    driver: str = "everywhere"
    ipp: bool = True
    lpd: bool = False
    raw_port: int | None = None
    smb: bool = False
    announce: bool = True
    access: Access = "users"
    users: list[uuid.UUID] = Field(default_factory=list)
    groups: list[uuid.UUID] = Field(default_factory=list)
    defaults: Defaults = Field(default_factory=Defaults)
    default: bool = False

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not NAME_RE.match(v):
            raise ValueError("naam: alleen letters, cijfers, - en _ (hoogstens 64)")
        return v

    @field_validator("info", "location")
    @classmethod
    def _short(cls, v: str) -> str:
        v = v.strip()
        if len(v) > 127 or any(ord(c) < 32 for c in v):
            raise ValueError("te lang of met stuurtekens")
        return v

    @field_validator("uri")
    @classmethod
    def _uri(cls, v: str) -> str:
        v = v.strip()
        scheme = v.split(":", 1)[0].lower()
        if scheme not in URI_SCHEMES or "://" not in v or len(v) > 1024:
            raise ValueError("adres: ipp://, ipps://, socket://, lpd://, smb:// of http(s)://")
        if any(ord(c) <= 32 for c in v):
            raise ValueError("adres zonder spaties")
        return v

    @field_validator("driver")
    @classmethod
    def _driver(cls, v: str) -> str:
        if v in DRIVERS:
            return v
        if v.startswith("ppd:") and 4 < len(v) <= 1024 and "\n" not in v:
            return v
        if re.fullmatch(r"upload:[0-9a-f]{64}", v):
            return v
        raise ValueError("onbekende driver")

    @field_validator("raw_port")
    @classmethod
    def _raw_port(cls, v: int | None) -> int | None:
        if v is not None and v not in RAW_PORTS:
            raise ValueError("raw-poort: 9100 tot 9109")
        return v

    def fingerprint(self) -> str:
        """Wat CUPS van deze printer moet weten; verandert het, dan opnieuw toepassen."""
        shown = {
            "uri": self.uri,
            "driver": self.driver,
            "info": self.info,
            "location": self.location,
            "defaults": self.defaults.model_dump(),
        }
        return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()[:16]


class Config(BaseModel):
    printers: list[Printer] = Field(default_factory=list)

    def by_name(self, name: str) -> Printer | None:
        low = name.lower()
        for p in self.printers:
            if p.name.lower() == low:
                return p
        return None

    def default_printer(self) -> Printer | None:
        for p in self.printers:
            if p.default:
                return p
        return self.printers[0] if self.printers else None


def check(config: Config) -> str | None:
    """Een fout in het geheel (dubbele namen of poorten), of None."""
    names: set[str] = set()
    ports: set[int] = set()
    for p in config.printers:
        if p.name.lower() in names:
            return f"De naam {p.name} staat er al"
        names.add(p.name.lower())
        if p.driver == "everywhere" and not p.uri.lower().startswith(("ipp://", "ipps://")):
            return (
                f"{p.name}: zonder driver (IPP Everywhere/AirPrint) gaat alleen met een ipp://- of "
                "ipps://-adres; kies een andere driver"
            )
        if p.raw_port is not None:
            if p.raw_port in ports:
                return f"Raw-poort {p.raw_port} is al van een andere printer"
            ports.add(p.raw_port)
    if sum(1 for p in config.printers if p.default) > 1:
        return "Er kan maar één standaardprinter zijn"
    return None


async def load(session: AsyncSession) -> Config:
    row = await session.get(Setting, KEY, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    try:
        return Config.model_validate(value)
    except ValueError:
        # Een kapotte rij laat de rest niet vallen: zonder printers verder (Beheer toont het)
        return Config()


async def save(session: AsyncSession, config: Config) -> None:
    value = json.loads(config.model_dump_json())
    row = await session.get(Setting, KEY)
    if row is None:
        session.add(Setting(key=KEY, value=value))
    else:
        row.value = value
    await session.commit()


# -- wie mag -------------------------------------------------------------------------------------


class Who(BaseModel):
    """Wie print: een gebruiker (met zijn groepen), of iemand zonder login uit het LAN."""

    user_id: uuid.UUID | None = None
    email: str = ""
    name: str = ""
    admin: bool = False
    guest: bool = False
    groups: frozenset[uuid.UUID] = frozenset()
    ip: str = ""

    @property
    def ident(self) -> str:
        """De naam van de opdracht in CUPS (job-originating-user-name)."""
        return self.email or f"anoniem@{self.ip or 'lan'}"


async def who_of(session: AsyncSession, user: User, ip: str = "") -> Who:
    groups = await session.scalars(
        select(GroupMember.group_id).where(GroupMember.user_id == user.id)
    )
    return Who(
        user_id=user.id,
        email=user.email,
        name=user.display_name or user.email.split("@")[0],
        admin=user.role == "admin",
        guest=user.role == "guest",
        groups=frozenset(groups),
        ip=ip,
    )


def may_print(printer: Printer, who: Who) -> bool:
    if printer.access == "lan":
        return True
    if who.user_id is None:
        return False
    if who.admin:
        return True
    if printer.access == "users":
        return not who.guest
    return who.user_id in printer.users or bool(who.groups & set(printer.groups))


def needs_login(printer: Printer) -> bool:
    return printer.access != "lan"


# -- toestellen zonder login (LPD, raw, en IPP zonder wachtwoord) --------------------------------


def parse_clients(text: str) -> list[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, str]]:
    """De optie "Toestellen zonder login": per regel (of gescheiden door ; of ,) een IP of subnet
    en een e-mailadres. Foute stukken vallen weg (Beheer toont de optie zoals ze is)."""
    out = []
    for line in re.split(r"[\n;,]", text or ""):
        parts = line.split("#", 1)[0].split()
        if len(parts) != 2 or "@" not in parts[1]:
            continue
        try:
            out.append((ipaddress.ip_network(parts[0], strict=False), parts[1].lower()))
        except ValueError:
            continue
    return out


def client_email(clients: list, ip: str) -> str | None:
    """Het e-mailadres voor dit IP (de smalste regel wint), of None."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    best = None
    for net, email in clients:
        if addr.version == net.version and addr in net:
            if best is None or net.prefixlen > best[0].prefixlen:
                best = (net, email)
    return best[1] if best else None


async def who_by_email(session: AsyncSession, email: str, ip: str) -> Who | None:
    user = await session.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if user is None or user.disabled_at is not None:
        return None
    return await who_of(session, user, ip)


def public(printer: Printer) -> dict[str, Any]:
    return json.loads(printer.model_dump_json())
