"""Het eigen adres van de browser (plugin chromium, haakpunt own_host; docs/browser.md).

Alles op die hostnaam komt hier (main.OwnHosts), nooit bij de API of de web-app van het platform:

- GET /.platform/enter?t=<ticket>: het ticket inwisselen (gate.redeem: één keer, 1 minuut), het
  cookie zetten en naar / (303). Zo staat het ticket niet in de geschiedenis.
- al het andere: met een geldig cookie (gate.check) naar de container, anders een korte pagina
  (401: open de browser via het platform).

Doorgeven (HTTP, gestreamd in beide richtingen):
- naar de container: de methode, het pad en de query zoals ze binnenkwamen, de koppen van de
  browser behalve hop-by-hop, Host, Cookie, Authorization en X-Forwarded-*/Forwarded/X-Real-IP;
  erbij Host (die van het eigen adres: de container vergelijkt Origin daarmee),
  Authorization: Basic (gebruiker en wachtwoord uit de opties: de container vraagt dat) en
  X-Forwarded-Proto/-Host/-For;
- terug: de status en de koppen, behalve hop-by-hop en wat een andere site of het platform kan
  raken (Set-Cookie met Domain of met de naam van ons cookie, Clear-Site-Data, Alt-Svc, HSTS,
  rapportage). Nooit WWW-Authenticate: een 401 van de container wordt een 502 (het wachtwoord in
  de opties klopt niet), anders vraagt de browser zelf om een wachtwoord. Een Location naar het
  eigen adres of de container wordt een pad;
- downloads (/files/… en /api/files/…, zonder / op het eind): Content-Security-Policy: sandbox en
  Content-Disposition: attachment als die er niet is. Een HTML-bestand dat de browser downloadde,
  draait zo nooit als pagina op het eigen adres.

WebSockets: app/office/tunnel.py vraagt upgrade() (waarheen en met welke kop), admit() en still()
(dezelfde poort), en idle_seconds. Daar staat de volgorde van de controles (Origin, poort 80, het
cookie, de grenzen).
"""

from __future__ import annotations

import asyncio
import base64
import html
import logging
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import anyio
import httpx
from starlette.datastructures import Headers

from app import plugins
from app.chromium import PLUGIN, gate
from app.config import Settings, get_settings
from app.office.gate import GateUser
from app.office.tunnel import parse_head

log = logging.getLogger("platform.chromium")

ENTER = "/.platform/enter"
IDLE_SECONDS = 900.0  # een WebSocket zonder één byte: dicht (de stroom stuurt zelf beelden)
CONNECT_SECONDS = 5.0
READ_SECONDS = 300.0
PROBE_SECONDS = 3.0
PROBE_TTL = 30.0

HOP = frozenset(
    {
        b"connection",
        b"keep-alive",
        b"proxy-authenticate",
        b"proxy-authorization",
        b"proxy-connection",
        b"te",
        b"trailer",
        b"transfer-encoding",
        b"upgrade",
    }
)
# Nooit naar de container: wie de browser is en waar hij vandaan komt, zegt het platform
REQUEST_DROP = HOP | {
    b"host",
    b"cookie",
    b"authorization",
    b"forwarded",
    b"x-forwarded-for",
    b"x-forwarded-host",
    b"x-forwarded-proto",
    b"x-forwarded-port",
    b"x-forwarded-prefix",
    b"x-real-ip",
    b"selkies-authorization",
}
# Nooit terug naar de browser
RESPONSE_DROP = HOP | {
    b"www-authenticate",
    b"clear-site-data",
    b"alt-svc",
    b"strict-transport-security",
    b"public-key-pins",
    b"public-key-pins-report-only",
    b"report-to",
    b"reporting-endpoints",
    b"nel",
    b"server",
    b"x-powered-by",
}
# Koppen van de upgrade die naar de container mogen (WebSocket); de rest nooit
WS_PASS = frozenset(
    {
        b"upgrade",
        b"connection",
        b"sec-websocket-key",
        b"sec-websocket-version",
        b"sec-websocket-protocol",
        b"sec-websocket-extensions",
        b"origin",
        b"user-agent",
        b"accept-language",
        b"pragma",
        b"cache-control",
    }
)
DOWNLOADS = ("/files/", "/api/files/")


@dataclass(frozen=True)
class Target:
    """Waar de browser staat: zijn eigen adres en de container, als origin (zonder pad)."""

    origin: str  # https://browser.voorbeeld.be, of "" (niet ingevuld)
    upstream: str  # http://192.168.10.147:3000, of ""
    auth: str  # "Basic …", of "" (geen wachtwoord ingevuld)

    @property
    def ready(self) -> bool:
        return bool(self.origin and self.upstream)


@dataclass(frozen=True)
class Upgrade:
    """Een WebSocket naar de container: het adres en de herschreven upgrade."""

    upstream: Any  # SplitResult van de container
    request: bytes


def origin_of(value: Any) -> str:
    """scheme://host[:poort] van een adres zonder pad (of alleen /), of "" als het dat niet is."""
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        parts = urlsplit(value.strip())
        parts.port  # noqa: B018 - een ongeldige poort geeft ValueError
    except ValueError:
        return ""
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or parts.username is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        return ""
    return f"{parts.scheme}://{parts.netloc.lower()}"


def target_of(state: dict[str, dict[str, Any]]) -> Target:
    opts = plugins.options_of(state, PLUGIN)
    password = str(opts.get("password") or "")
    user = str(opts.get("user") or "").strip()
    auth = ""
    if password:
        auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode("ascii")
    return Target(origin_of(opts.get("address")), origin_of(opts.get("url")), auth)


def _settings(app: Any) -> Settings:
    """De instellingen van de app (de runtime van de plugins), anders die uit de omgeving."""
    runtime = getattr(getattr(app, "state", None), "plugins", None)
    settings = getattr(runtime, "settings", None)
    return settings if isinstance(settings, Settings) else get_settings()


# --- naar de container (HTTP) ---

_transport: httpx.AsyncBaseTransport | None = None  # tests: een nep-container
_client_for: list[Any] = [None, None]  # [de loop, de client]


def _client() -> httpx.AsyncClient:
    loop = asyncio.get_running_loop()
    client = _client_for[1]
    if _client_for[0] is not loop or client is None or client.is_closed:
        client = httpx.AsyncClient(
            transport=_transport,
            timeout=httpx.Timeout(READ_SECONDS, connect=CONNECT_SECONDS),
            follow_redirects=False,
            trust_env=False,  # de container staat in het LAN: nooit via een proxy uit de omgeving
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=16),
        )
        _client_for[:] = [loop, client]
    return client


def _header(scope, name: bytes) -> str:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return ""


def _client_ip(scope) -> str:
    client = scope.get("client")
    return client[0] if client else ""


def request_headers(scope, target: Target) -> list[tuple[bytes, bytes]]:
    """De koppen naar de container (zie boven)."""
    host = _header(scope, b"host").encode("latin-1")
    out = [(k, v) for k, v in scope.get("headers", []) if k.lower() not in REQUEST_DROP]
    out += [
        (b"host", host),
        (b"x-forwarded-proto", str(scope.get("scheme") or "http").encode()),
        (b"x-forwarded-host", host),
    ]
    if ip := _client_ip(scope):
        out.append((b"x-forwarded-for", ip.encode("latin-1")))
    if target.auth:
        out.append((b"authorization", target.auth.encode("ascii")))
    return out


def _cookie_ok(value: bytes) -> bool:
    """Een Set-Cookie van de container mag door: alleen voor deze host (geen Domain, dus ook niet
    voor het platform op een broer-domein) en nooit met de naam van ons cookie."""
    text = value.decode("latin-1")
    name = text.split("=", 1)[0].strip()
    if name.lower() == gate.COOKIE.lower():
        return False
    return not any(a.strip().lower().startswith("domain") for a in text.split(";")[1:])


def _location(value: bytes, target: Target, host: str) -> bytes:
    """Een Location naar het eigen adres of naar de container wordt een pad (de container ziet
    http, en zijn eigen adres is in de browser niet bereikbaar)."""
    text = value.decode("latin-1")
    try:
        parts = urlsplit(text)
    except ValueError:
        return value
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return value
    netloc = parts.netloc.lower()
    if netloc != host.lower() and f"{parts.scheme}://{netloc}" != target.upstream:
        return value
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    if parts.fragment:
        path += "#" + parts.fragment
    return path.encode("latin-1")


def response_headers(
    raw: list[tuple[bytes, bytes]], target: Target, host: str, path: str
) -> list[tuple[bytes, bytes]]:
    """De koppen terug naar de browser (zie boven)."""
    download = path.startswith(DOWNLOADS) and not path.endswith("/")
    out: list[tuple[bytes, bytes]] = []
    for name, value in raw:
        name = name.lower()
        if name in RESPONSE_DROP:
            continue
        if name == b"set-cookie" and not _cookie_ok(value):
            continue
        if name == b"location":
            value = _location(value, target, host)
        if download and name == b"content-security-policy":
            continue
        out.append((name, value))
    if download:
        out.append((b"content-security-policy", b"sandbox"))
        if not any(name == b"content-disposition" for name, _ in out):
            out.append((b"content-disposition", b"attachment"))
    return out


def _has_body(scope) -> bool:
    for key, value in scope.get("headers", []):
        if key == b"transfer-encoding":
            return True
        if key == b"content-length" and value.strip() not in (b"", b"0"):
            return True
    return False


async def proxy(scope, receive, send, target: Target) -> None:
    """Eén verzoek naar de container en het antwoord terug, gestreamd."""
    host = _header(scope, b"host")
    path = scope["path"]
    raw_path = scope.get("raw_path") or path.encode("utf-8")
    if not raw_path.startswith(b"/"):  # absolute-form of iets vreemds: nooit doorgeven
        await page(send, "bad")
        return
    url = target.upstream + raw_path.decode("latin-1")
    if query := scope.get("query_string"):
        url += "?" + query.decode("latin-1")
    body_done = anyio.Event()

    async def body():
        try:
            while True:
                message = await receive()
                if message["type"] != "http.request":
                    return  # de browser is weg: de container krijgt een te korte body
                if chunk := message.get("body", b""):
                    yield chunk
                if not message.get("more_body", False):
                    return
        finally:
            body_done.set()

    content = None
    if _has_body(scope):
        content = body()
    else:
        body_done.set()
    client = _client()
    try:
        request = client.build_request(
            scope["method"], url, headers=request_headers(scope, target), content=content
        )
    except httpx.InvalidURL:
        await page(send, "bad")
        return
    try:
        response = await client.send(request, stream=True)
    except (httpx.HTTPError, OSError) as e:
        log.warning("browser: de container antwoordt niet (%s)", type(e).__name__)
        await page(send, "down")
        return
    try:
        if response.status_code in (401, 407):
            log.warning("browser: de container weigert de login uit de opties")
            await page(send, "auth")
            return
        await send(
            {
                "type": "http.response.start",
                "status": response.status_code,
                "headers": response_headers(response.headers.raw, target, host, path),
            }
        )
        async with anyio.create_task_group() as group:

            async def gone() -> None:
                # Na de body: wacht op het weggaan van de browser, dan stoppen met lezen
                await body_done.wait()
                while (await receive())["type"] != "http.disconnect":
                    pass
                group.cancel_scope.cancel()

            group.start_soon(gone)
            try:
                async for chunk in response.aiter_raw():
                    await send({"type": "http.response.body", "body": chunk, "more_body": True})
                await send({"type": "http.response.body", "body": b"", "more_body": False})
            finally:
                group.cancel_scope.cancel()
    except (httpx.HTTPError, OSError) as e:
        # De container of de browser viel weg tijdens het antwoord: niets meer te sturen
        log.info("browser: antwoord afgebroken (%s)", type(e).__name__)
    finally:
        with anyio.CancelScope(shield=True):
            await response.aclose()


# --- korte pagina's van het platform zelf ---

PAGES: dict[str, tuple[int, str, str, str]] = {
    "login": (
        401,
        "Browser",
        "Je bent hier niet (meer) aangemeld. Open de browser via het platform: menu Meer → "
        "Browser.",
        "You are not signed in here (any more). Open the browser through the platform: menu "
        "More → Browser.",
    ),
    "ticket": (
        403,
        "Browser",
        "Deze link is verlopen of al gebruikt. Open de browser opnieuw via het platform.",
        "This link has expired or was already used. Open the browser again through the platform.",
    ),
    "bad": (400, "Browser", "Dit adres klopt niet.", "This address is not valid."),
    "method": (405, "Browser", "Dit kan hier niet.", "Not possible here."),
    "unset": (
        503,
        "Browser",
        "De browser is nog niet ingesteld (Beheer → Plugins → Browser).",
        "The browser is not set up yet (Admin → Plugins → Browser).",
    ),
    "down": (
        502,
        "Browser",
        "De browser (de container) antwoordt niet. Staat hij aan?",
        "The browser (the container) does not answer. Is it running?",
    ),
    "auth": (
        502,
        "Browser",
        "De container weigert het wachtwoord uit Beheer → Plugins → Browser.",
        "The container refuses the password from Admin → Plugins → Browser.",
    ),
}


async def page(send, kind: str) -> None:
    status, title, nl, en = PAGES[kind]
    body = (
        "<!doctype html><html lang=nl><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><h1>{html.escape(title)}</h1>"
        f"<p>{html.escape(nl)}</p><p lang=en>{html.escape(en)}</p>"
    ).encode()
    try:
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"text/html; charset=utf-8"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
    except OSError:  # de browser is al weg
        pass


# --- de haak ---


class Host:
    """De haak own_host van de browser: een ASGI-app voor het eigen adres, en voor de tunnel
    van app/office/tunnel.py de WebSockets."""

    idle_seconds = IDLE_SECONDS

    async def __call__(self, scope, receive, send) -> None:
        app = scope.get("app")
        settings = _settings(app)
        target = target_of(plugins.current())
        if scope["path"] == ENTER:
            await self._enter(scope, send, app, settings)
            return
        if await gate.check(app, settings, Headers(scope=scope)) is None:
            await page(send, "login")
            return
        if not target.ready:
            await page(send, "unset")
            return
        await proxy(scope, receive, send, target)

    async def _enter(self, scope, send, app, settings: Settings) -> None:
        if scope["method"] != "GET":
            await page(send, "method")
            return
        query = parse_qs((scope.get("query_string") or b"").decode("latin-1"))
        token = (query.get("t") or [""])[0]
        user = gate.redeem(settings, token) if token else None
        if user is None or not await gate.allowed(app, settings, user):
            await page(send, "ticket")
            return
        cookie = gate.set_cookie(gate.gate_token(settings, user), scope.get("scheme") == "https")
        await send(
            {
                "type": "http.response.start",
                "status": 303,
                "headers": [
                    (b"location", b"/"),
                    (b"set-cookie", cookie),
                    (b"cache-control", b"no-store"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"content-length", b"0"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": b""})

    # --- voor de tunnel (WebSockets) ---

    def upgrade(self, head: bytes, *, host: str, scheme: str, client: str | None) -> Upgrade | None:
        """Waar de WebSocket heen gaat, met de upgrade zoals de container hem krijgt; None als de
        browser niet ingesteld is. ValueError als de kop niet klopt."""
        target = target_of(plugins.current())
        if not target.ready:
            return None
        method, path, headers = parse_head(head)
        if not path.startswith(b"/"):
            raise ValueError("geen pad")
        out = [method + b" " + path + b" HTTP/1.1", b"Host: " + host.encode("latin-1")]
        for name, value in headers:
            if name in WS_PASS:
                out.append(name + b": " + value)
        if target.auth:
            out.append(b"Authorization: " + target.auth.encode("ascii"))
        out += [
            b"X-Forwarded-Proto: " + scheme.encode(),
            b"X-Forwarded-Host: " + host.encode("latin-1"),
        ]
        if client:
            out.append(b"X-Forwarded-For: " + client.encode())
        return Upgrade(urlsplit(target.upstream), b"\r\n".join(out) + b"\r\n\r\n")

    async def admit(self, headers: Headers, app: Any) -> GateUser | None:
        return await gate.check(app, _settings(app), headers)

    async def still(self, user: GateUser, app: Any) -> bool:
        return await gate.still(app, _settings(app), user)

    def forget_login(self, family) -> None:
        gate.forget_login(family)

    def forget_user(self, user_id) -> None:
        gate.forget_user(user_id)


HOST = Host()


# --- de stand voor /browser ---

_probed: dict[tuple[str, str], tuple[float, str]] = {}


async def probe(target: Target, now: float | None = None) -> str:
    """ "ok", "auth" (de container weigert de login) of "down"; 30 s onthouden."""
    t = time.monotonic() if now is None else now
    key = (target.upstream, target.auth)
    hit = _probed.get(key)
    if hit is not None and t - hit[0] < PROBE_TTL:
        return hit[1]
    headers = {"authorization": target.auth} if target.auth else {}
    try:
        async with httpx.AsyncClient(
            transport=_transport, timeout=PROBE_SECONDS, follow_redirects=False, trust_env=False
        ) as client:
            response = await client.get(target.upstream + "/api/health", headers=headers)
        if response.status_code in (401, 403, 407):
            found = "auth"
        else:
            found = "ok" if response.status_code < 500 else "down"
    except (httpx.HTTPError, OSError):
        found = "down"
    _probed[key] = (t, found)
    return found


def clear() -> None:
    """Tests: alles vergeten."""
    _probed.clear()
    _client_for[:] = [None, None]
    gate.forget()
