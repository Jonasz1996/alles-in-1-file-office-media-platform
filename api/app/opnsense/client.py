"""Praten met OPNsense (plugin opnsense, docs/opnsense.md).

De API (sleutel en geheim als Basic auth, zoals OPNsense het wil), alleen wat dit nodig heeft:
- GET  /api/core/backup/providers        de verbinding testen (zelfde recht als hieronder)
- GET  /api/core/backup/download/this    de config zoals ze nu is (de nieuwste in /conf/backup);
       een oudere OPNsense zonder dat adres: GET /api/backup/backup/download (plugin
       os-api-backup)
- GET  /api/core/backup/backups/this     de eigen geschiedenis van OPNsense (/conf/backup)
- POST /api/core/backup/revert_backup/<id>  terug naar een versie uit die geschiedenis
- POST /api/core/system/reboot           herstarten (na terugzetten)
Recht voor de sleutel: "Diagnostics: Configuration History" (api/core/backup/*), voor
herstarten ook "Diagnostics: Reboot System".

Volledig terugzetten (elke versie, ook op een nieuw geïnstalleerde OPNsense) kan OPNsense niet via
de API: dat gaat zoals in de webinterface (System → Configuration → Backups → Restore). Daarvoor
logt dit in met gebruikersnaam en wachtwoord (niet bewaard), met het CSRF-token uit de pagina, en
stuurt het formulier van diag_backup.php met het bestand.

Fouten zijn OpnError met een vaste code en tekst; het geheim staat nooit in een fout of log.
"""

from __future__ import annotations

import html
import re
import ssl
from dataclasses import dataclass
from typing import Any

import httpx

from app.opnsense.config import MAX_BYTES

TIMEOUT = 30.0
# Na het terugzetten laadt OPNsense alles opnieuw: dat kan even duren
RESTORE_TIMEOUT = 180.0
AGENT = "platform-opnsense"
HISTORY = "Diagnostics: Configuration History"
REBOOT = "Diagnostics: Reboot System"
BACKUPS = "System: Configuration: Backups"
BACKUP_ID = re.compile(r"^config-[0-9]{1,12}(\.[0-9]{1,9})?(_[0-9]{1,20})?\.xml$")
_transport: httpx.AsyncBaseTransport | None = None  # tests

# De velden die csrf.inc van OPNsense in elk formulier zet, en het token voor Ajax
_HIDDEN = re.compile(
    r'<input type="hidden" name="([A-Za-z0-9_-]{8,64})" value="([A-Za-z0-9_-]{8,64})" '
    r'autocomplete="new-password"'
)
_HEADER = re.compile(r'setRequestHeader\("X-CSRFToken",\s*"([A-Za-z0-9_-]{8,64})"')
_ALERT = re.compile(
    r'<div class="alert alert-(danger|info)"[^>]*>(.*?)</div>\s*</div>', re.S | re.I
)
_TAG = re.compile(r"<[^>]+>")


class OpnError(Exception):
    """Een vaste fout voor de API: code, Nederlandse tekst, HTTP-status en parameters."""

    def __init__(self, code: str, message: str, status: int = 502, **params: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.params = params


@dataclass(frozen=True)
class Target:
    url: str
    key: str
    secret: str
    verify: bool

    @property
    def ready(self) -> bool:
        return bool(self.url and self.key and self.secret)


def target(options: dict[str, Any]) -> Target:
    """De firewall uit de instellingen van de plugin."""
    return Target(
        url=str(options.get("url") or "").strip().rstrip("/"),
        key=str(options.get("api_key") or "").strip(),
        secret=str(options.get("api_secret") or "").strip(),
        verify=bool(options.get("verify_tls")),
    )


def clean_url(url: str) -> str:
    """Een adres van OPNsense (http of https, zonder pad), of OpnError."""
    url = url.strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.\-\[\]:]{1,253}", url):
        raise OpnError("opnsense_url", "Geef het adres van OPNsense, bv. https://192.168.1.1", 422)
    return url


def _ready(t: Target) -> None:
    if not t.ready:
        raise OpnError(
            "opnsense_not_configured",
            "Vul eerst het adres, de API-sleutel en het geheim in (Beheer → Plugins → OPNsense)",
            409,
        )
    clean_url(t.url)


def _client(t: Target, timeout: float = TIMEOUT, *, api: bool = True) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=t.url,
        timeout=timeout,
        verify=t.verify,
        transport=_transport,
        auth=(t.key, t.secret) if api else None,
        follow_redirects=api,
        headers={"User-Agent": AGENT},
    )


def _unreachable(e: Exception) -> OpnError:
    text = str(e)
    if isinstance(e, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in text:
        return OpnError(
            "opnsense_tls",
            "Het certificaat van OPNsense is niet te controleren (zelfondertekend?): zet "
            "'Certificaat controleren' uit, of geef OPNsense een geldig certificaat",
        )
    if isinstance(e, httpx.TimeoutException):
        return OpnError("opnsense_unreachable", "OPNsense antwoordt niet (time-out)", 504)
    return OpnError("opnsense_unreachable", "OPNsense is niet bereikbaar")


def _check(r: httpx.Response, right: str) -> None:
    if r.status_code == 401:
        raise OpnError("opnsense_auth", "OPNsense weigert de API-sleutel of het geheim")
    if r.status_code == 403:
        raise OpnError(
            "opnsense_forbidden",
            f"De API-sleutel mag dit niet: geef het recht '{right}'",
            right=right,
        )
    if r.status_code == 404:
        raise OpnError("opnsense_not_found", "Dit kent deze OPNsense niet (te oude versie?)")
    if r.status_code >= 400:
        raise OpnError(
            "opnsense_status", f"OPNsense gaf fout {r.status_code}", status_code=r.status_code
        )


async def _bytes(client: httpx.AsyncClient, path: str) -> httpx.Response | bytes:
    """GET met een grens op de grootte; een fout antwoord komt terug zoals het is."""
    try:
        async with client.stream("GET", path) as r:
            if r.status_code >= 300:
                await r.aread()
                return r
            out = bytearray()
            async for chunk in r.aiter_bytes():
                out += chunk
                if len(out) > MAX_BYTES:
                    raise OpnError("opnsense_too_large", "Te groot voor een config (hooguit 50 MB)")
            return bytes(out)
    except httpx.HTTPError as e:
        raise _unreachable(e) from None


async def _json(client: httpx.AsyncClient, method: str, path: str, right: str) -> Any:
    try:
        if method == "GET":
            r = await client.get(path)
        else:
            r = await client.post(path, json={})
    except httpx.HTTPError as e:
        raise _unreachable(e) from None
    _check(r, right)
    try:
        return r.json()
    except ValueError:
        raise OpnError("opnsense_bad_response", "OPNsense gaf een onverwacht antwoord") from None


async def test(t: Target) -> None:
    """Werkt de verbinding, en mag de sleutel de back-ups lezen?"""
    _ready(t)
    async with _client(t) as c:
        await _json(c, "GET", "/api/core/backup/providers", HISTORY)


async def download(t: Target) -> bytes:
    """De config zoals ze nu is (XML, nog niet nagekeken)."""
    _ready(t)
    async with _client(t) as c:
        got = await _bytes(c, "/api/core/backup/download/this")
        right = HISTORY
        if isinstance(got, httpx.Response) and got.status_code == 404:
            got = await _bytes(c, "/api/backup/backup/download")
            right = BACKUPS
        if isinstance(got, httpx.Response):
            _check(got, right)
            raise OpnError("opnsense_bad_response", "OPNsense gaf een onverwacht antwoord")
        return got


async def history(t: Target) -> list[dict[str, Any]]:
    """De eigen geschiedenis van OPNsense: [{id, time, description, username}], nieuwste eerst."""
    _ready(t)
    async with _client(t) as c:
        data = await _json(c, "GET", "/api/core/backup/backups/this", HISTORY)
    items = data.get("items") if isinstance(data, dict) else None
    out = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, dict) and BACKUP_ID.match(str(item.get("id") or "")):
            out.append(
                {
                    "id": str(item["id"]),
                    "time": str(item.get("time") or ""),
                    "description": str(item.get("description") or "")[:500],
                    "username": str(item.get("username") or "")[:200],
                }
            )
    return out


async def revert(t: Target, backup_id: str) -> None:
    """Terug naar een versie uit de geschiedenis van OPNsense."""
    _ready(t)
    if not BACKUP_ID.match(backup_id):
        raise OpnError("opnsense_not_in_history", "Deze versie staat niet meer in OPNsense", 409)
    async with _client(t, RESTORE_TIMEOUT) as c:
        data = await _json(c, "POST", f"/api/core/backup/revert_backup/{backup_id}", HISTORY)
    status = data.get("status") if isinstance(data, dict) else None
    if status == "not_found":
        raise OpnError("opnsense_not_in_history", "Deze versie staat niet meer in OPNsense", 409)
    if status != "reverted":
        raise OpnError("opnsense_restore_failed", "OPNsense zette de versie niet terug")


async def reboot(t: Target) -> None:
    _ready(t)
    async with _client(t) as c:
        data = await _json(c, "POST", "/api/core/system/reboot", REBOOT)
    if not isinstance(data, dict) or data.get("status") != "ok":
        raise OpnError("opnsense_reboot_failed", "OPNsense herstartte niet")


# --- volledig terugzetten via de webinterface -------------------------------------------------


def _csrf(page: str) -> dict[str, str]:
    """Het CSRF-token van OPNsense: als formulierveld, anders als kop (X-CSRFToken)."""
    m = _HIDDEN.search(page)
    if m:
        return {"field": m.group(1), "token": m.group(2)}
    m = _HEADER.search(page)
    if m:
        return {"field": "", "token": m.group(1)}
    raise OpnError("opnsense_bad_response", "Dit lijkt de webinterface van OPNsense niet")


def _plain(fragment: str) -> str:
    text = _TAG.sub(" ", fragment)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return text.replace("×", "").replace("Close", "").strip()[:500]


def _alerts(page: str) -> tuple[str, str]:
    """(fout, melding) uit een pagina van de webinterface."""
    errors, infos = [], []
    for kind, body in _ALERT.findall(page):
        (errors if kind.lower() == "danger" else infos).append(_plain(body))
    return " ".join(e for e in errors if e), " ".join(i for i in infos if i)


async def _gui(client: httpx.AsyncClient, method: str, path: str, **kw: Any) -> httpx.Response:
    try:
        return await client.request(method, path, **kw)
    except httpx.HTTPError as e:
        raise _unreachable(e) from None


def _with_token(csrf: dict[str, str], data: dict[str, str]) -> tuple[dict[str, str], dict]:
    if csrf["field"]:
        return {csrf["field"]: csrf["token"], **data}, {}
    return data, {"X-CSRFToken": csrf["token"]}


async def gui_restore(
    url: str,
    username: str,
    password: str,
    xml: bytes,
    *,
    verify: bool,
    reboot_after: bool,
    keep_console: bool,
) -> str:
    """De hele config terugzetten zoals in de webinterface. Geeft de melding van OPNsense."""
    url = clean_url(url)
    t = Target(url=url, key="", secret="", verify=verify)
    async with _client(t, RESTORE_TIMEOUT, api=False) as c:
        r = await _gui(c, "GET", "/")
        moved = r.headers.get("location", "")
        if r.status_code in (301, 302, 307, 308) and moved.startswith("https://"):
            raise OpnError(
                "opnsense_url", f"OPNsense stuurt door naar {moved[:200]}: gebruik dat adres", 422
            )
        if r.status_code >= 400:
            raise OpnError("opnsense_bad_response", "Dit lijkt de webinterface van OPNsense niet")
        data, headers = _with_token(
            _csrf(r.text), {"usernamefld": username, "passwordfld": password, "login": "1"}
        )
        r = await _gui(c, "POST", "/", data=data, headers=headers)
        if r.status_code == 403:
            raise OpnError("opnsense_bad_response", "OPNsense weigerde het formulier (CSRF)")
        if r.status_code not in (301, 302, 303):
            raise OpnError(
                "opnsense_login", "OPNsense weigert de gebruikersnaam of het wachtwoord", 422
            )
        r = await _gui(c, "GET", "/diag_backup.php")
        if r.status_code in (301, 302, 303) or "usernamefld" in r.text:
            raise OpnError(
                "opnsense_forbidden",
                f"Deze gebruiker mag dit niet: geef het recht '{BACKUPS}'",
                right=BACKUPS,
            )
        if r.status_code >= 400:
            _check(r, BACKUPS)
        fields = {"restore": "Restore configuration"}
        if reboot_after:
            fields["rebootafterrestore"] = "on"
        if keep_console:
            fields["keepconsole"] = "on"
        data, headers = _with_token(_csrf(r.text), fields)
        r = await _gui(
            c,
            "POST",
            "/diag_backup.php",
            data=data,
            headers=headers,
            files={"conffile": ("config.xml", xml, "text/xml")},
        )
        if r.status_code >= 400:
            _check(r, BACKUPS)
        error, message = _alerts(r.text)
        if error:
            raise OpnError("opnsense_restore_failed", f"OPNsense: {error}", 422, detail=error)
        if not message:
            raise OpnError("opnsense_bad_response", "OPNsense gaf een onverwacht antwoord")
        return message
