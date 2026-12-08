"""Statusadres in het LAN (plugin statusadres, Jonas 8-12, voor de tegel "API-sleutels en
verbruik" van zijn homepage): `GET /api/v1/status/opensubtitles`, zonder login en zonder sleutel,
alleen vanuit het eigen netwerk.

- Antwoord: `{"opensubtitles": {"status", "remaining_downloads", "allowed_downloads",
  "downloads_count", "reset_time_utc", "checked_at"}}` (en `error` bij een fout). status:
  - `ok`: zoals OpenSubtitles het in /infos/user zegt;
  - `stale`: de vraag aan OpenSubtitles lukte nu niet; de laatste goede tellers met hun tijd;
  - `not_configured`: geen sleutel van OpenSubtitles in Beheer → Media → Ondertitels;
  - `no_account`: een sleutel zonder account: dan geeft OpenSubtitles geen tellers;
  - `error`: nog nooit gelukt sinds de start of sinds een andere sleutel (`error`: refused,
    limited of failed).
  Nooit de sleutel, de gebruikersnaam, het wachtwoord, het user_id of het niveau van het account.
- Gecachet: hoogstens één vraag aan OpenSubtitles per CACHE_S, één tegelijk (wie intussen vraagt,
  wacht op dat antwoord). Het token van /login gaat TOKEN_S mee (OpenSubtitles vraagt niet bij
  elke aanvraag opnieuw in te loggen); bij een geweigerd token één keer opnieuw inloggen. Een
  andere sleutel of een ander account in Beheer telt meteen (een vingerafdruk, alleen in het
  geheugen).
- reset_time_utc: /infos/user zegt het niet. OpenSubtitles zet de teller om middernacht UTC terug
  (hun melding bij een volle teller: "Your quota will be renewed in … (… 23:59:59 UTC)"), dus de
  eerstvolgende middernacht UTC na checked_at.
- Alleen het LAN: het adres van wie vraagt én elk adres in X-Forwarded-For, X-Real-IP en
  Forwarded moet in LAN liggen (10/8, 172.16/12, 192.168/16, loopback, link-local, fc00::/7),
  anders 403 lan_only. Zo komt niemand er via Nginx Proxy Manager van buiten bij, ook niet als
  PLATFORM_TRUSTED_PROXIES leeg is (dan lijkt NPM zelf de vrager).
"""

from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import logging
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app import errors
from app.arr import opensubs
from app.arr import settings as arr_settings
from app.config import Settings, get_settings
from app.db import Session

log = logging.getLogger("platform.statusadres")

router = APIRouter(prefix="/api/v1/status", tags=["status"])
Config = Annotated[Settings, Depends(get_settings)]

CACHE_S = 15 * 60
TOKEN_S = 12 * 3600
# Login + /infos/user samen; daarna geldt het als mislukt (de homepage wacht niet eindeloos)
ASK_S = 30.0

LAN = tuple(
    ipaddress.ip_network(n)
    for n in (
        "10.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
    )
)
# Forwarded: for=192.0.2.60;proto=http, for="[2001:db8::1]:4711"
_FOR = re.compile(r"(?i)\bfor\s*=\s*(\"[^\"]*\"|[^;,\s]+)")


def _in_lan(value: str) -> bool:
    value = value.strip().strip('"')
    if value.startswith("["):
        value = value[1:].split("]", 1)[0]
    elif value.count(":") == 1:  # IPv4 met poort
        value = value.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False  # "unknown", een verborgen naam: niet te controleren, dus niet het LAN
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip in net for net in LAN)


def from_lan(request: Request) -> bool:
    """Wie vraagt én elke proxy daartussen ligt in het LAN."""
    if request.client is None or not _in_lan(request.client.host):
        return False
    seen: list[str] = []
    for line in request.headers.getlist("x-forwarded-for"):
        seen += [part for part in line.split(",") if part.strip()]
    seen += request.headers.getlist("x-real-ip")
    for line in request.headers.getlist("forwarded"):
        seen += [m.group(1) for m in _FOR.finditer(line)]
    return all(_in_lan(value) for value in seen)


class _Cache:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.start("")

    def start(self, key: str) -> None:
        """Een andere sleutel of een ander account: alles van de vorige vergeten (het slot
        blijft: wie wacht, wacht op hetzelfde)."""
        self.key = key  # vingerafdruk van sleutel en account
        self.at = 0.0  # monotonic van de laatste vraag aan OpenSubtitles
        self.answer: dict[str, Any] | None = None
        self.good: tuple[opensubs.UserInfo, datetime] | None = None
        self.token: str | None = None
        self.base = opensubs.API
        self.token_until = 0.0


CACHE = _Cache()


def _fingerprint(conf: arr_settings.OpenSubsConf) -> str:
    raw = "\0".join((conf.key, conf.username or "", conf.password or ""))
    return hashlib.sha256(raw.encode()).hexdigest()


def _utc(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def reset_after(moment: datetime) -> datetime:
    """De eerstvolgende middernacht UTC na `moment`."""
    day = moment.astimezone(UTC).date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def _answer(
    status: str,
    counts: tuple[opensubs.UserInfo, datetime] | None = None,
    error: str | None = None,
) -> dict[str, Any]:
    info, checked = counts if counts else (None, None)
    out: dict[str, Any] = {
        "status": status,
        "remaining_downloads": info.remaining if info else None,
        "allowed_downloads": info.allowed if info else None,
        "downloads_count": info.used if info else None,
        "reset_time_utc": _utc(reset_after(checked)) if checked else None,
        "checked_at": _utc(checked) if checked else None,
    }
    if error:
        out["error"] = error
    return {"opensubtitles": out}


def _error_of(exc: BaseException) -> str:
    if isinstance(exc, opensubs.OpenSubsAuth):
        return "refused"
    if isinstance(exc, opensubs.OpenSubsQuota):
        return "limited"
    return "failed"


async def _ask(conf: arr_settings.OpenSubsConf) -> opensubs.UserInfo:
    async with arr_settings.http_client() as client:
        s = arr_settings.opensubs_session(client, conf)
        if CACHE.token and time.monotonic() < CACHE.token_until:
            s.resume(CACHE.token, CACHE.base)
            try:
                return await s.user_info()
            except opensubs.OpenSubsAuth:
                s.forget()  # het token verliep: één keer opnieuw inloggen
        CACHE.token = None
        await s.login()
        if s.token:
            CACHE.token, CACHE.base = s.token, s.base
            CACHE.token_until = time.monotonic() + TOKEN_S
        return await s.user_info()


async def opensubtitles(session: AsyncSession, settings: Settings) -> dict[str, Any]:
    conf = await arr_settings.load_opensubs(session, settings)
    if conf is None:
        return _answer("not_configured")
    if not conf.username:
        return _answer("no_account")
    key = _fingerprint(conf)
    async with CACHE.lock:
        if CACHE.key != key:
            CACHE.start(key)
        now = time.monotonic()
        if CACHE.answer is not None and now - CACHE.at < CACHE_S:
            return CACHE.answer
        CACHE.at = now
        try:
            with anyio.fail_after(ASK_S):
                info = await _ask(conf)
        except (opensubs.OpenSubsError, TimeoutError) as exc:
            # Nooit de tekst van de fout of een sleutel: alleen de soort
            log.warning("statusadres: OpenSubtitles gaf geen tellers (%s)", type(exc).__name__)
            error = _error_of(exc)
            CACHE.answer = (
                _answer("stale", CACHE.good, error) if CACHE.good else _answer("error", None, error)
            )
        else:
            CACHE.good = (info, datetime.now(UTC))
            CACHE.answer = _answer("ok", CACHE.good)
        return CACHE.answer


@router.get("/opensubtitles")
async def opensubtitles_status(
    request: Request, response: Response, session: Session, settings: Config
) -> dict[str, Any]:
    """Zonder login, alleen in het LAN: de tellers van OpenSubtitles voor vandaag."""
    if not from_lan(request):
        raise errors.fail(403, "lan_only", "Dit adres antwoordt alleen in het eigen netwerk")
    response.headers["Cache-Control"] = "no-store"
    return await opensubtitles(session, settings)
