"""Het e2e- en meetharnas (P0, frozen na P0; zie docs/fase-3/e2e.md).

Draait de echte server (`python -m app.serve`) als subproces met een eigen datamap, de
gebouwde web-app uit web/dist, vrije poorten en zonder rate limits, en een Chromium via
Playwright (Python). Starten vanuit api/:

    cd api && uv run --with playwright pytest ../e2e -m "not perf"

Wat hier staat, gebruiken ook de meetscripts in e2e/perf/ (die als los script draaien):
Server, Account, Browsers, standalone() en de hulpjes voor 2FA en CDP.

Bewaking: elke browsercontext krijgt een init-script dat CSP-schendingen
(securitypolicyviolation), console.error-regels die met "i18n:" beginnen, gelogde fouten (een
Error-object of een React-fout, zoals een foutgrens die logt) en onafgevangen fouten doorgeeft.
Eén treffer en de test faalt; een test die er een verwacht, haalt hem weg met Guard.take().
Faalt een context, dan staan de mislukte verzoeken van die context onder de problemen (alleen
als uitleg: een mislukt verzoek laat zelf niets falen).

Office (fase 4, O0-e2e): de fixtures office (nep-DS) en real_office (echte DS, E2E_REAL_DS),
office_browsers en real_browsers, en de optie office_frames van de bewaking. Het harnas zelf
staat in office_harness.py; uitleg in docs/fase-4/e2e.md.

Media (fase 5, M0-e2e): de fixtures media_app en media (een eigen Server met media aan en de
lokale worker), fake_providers, ffmpeg_count, media_browser en media_browsers, en de deadline
per mediatest (media_deadline, autouse). Het harnas zelf staat in media_harness.py; uitleg in
docs/fase-5/e2e.md.
"""

from __future__ import annotations

import base64
import collections
import contextlib
import hashlib
import itertools
import math
import os
import re
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest

E2E_DIR = Path(__file__).resolve().parent
REPO = E2E_DIR.parent
API_DIR = REPO / "api"
WEB_DIST = Path(os.environ.get("E2E_WEB_DIST") or REPO / "web" / "dist").resolve()
# Chromium in de sandbox (rev 1194, Chromium 141); elders die van Playwright zelf
SANDBOX_CHROMIUM = Path("/opt/pw-browsers/chromium")
PASSWORD = "e2e-wachtwoord-lang-genoeg"
# Hoe lang een access-token hier meegaat voordat we opnieuw inloggen (de server: 15 min)
TOKEN_SECONDS = 10 * 60

# app.* (totp, models, previews) importeren zoals de server dat doet
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))


def _loopback_without_proxy() -> None:
    """Verzoeken naar de testserver nooit via een proxy (de sandbox heeft er een)."""
    for key in ("NO_PROXY", "no_proxy"):
        parts = [p for p in os.environ.get(key, "").split(",") if p]
        for host in ("127.0.0.1", "localhost"):
            if host not in parts:
                parts.append(host)
        os.environ[key] = ",".join(parts)


_loopback_without_proxy()


_GIVEN_PORTS: set[int] = set()


def free_port() -> int:
    """Een vrije poort, en nooit twee keer dezelfde in deze sessie. De socket is dicht voor de
    poort gebruikt wordt, en de kernel geeft een poort die net weer vrij is soms opnieuw: zo
    kreeg de interne poort van office ooit dezelfde als de server (/internal/office/* gaf 404)."""
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port not in _GIVEN_PORTS:
            _GIVEN_PORTS.add(port)
            return port


# --- accounts ---


@dataclass
class Account:
    id: str
    email: str
    password: str
    display_name: str
    role: str
    root_id: str | None = None
    token: str | None = field(default=None, repr=False)
    token_at: float = field(default=0.0, repr=False)


_counter = itertools.count(1)


def unique_email(prefix: str = "e2e") -> str:
    return f"{prefix}-{next(_counter)}-{uuid.uuid4().hex[:8]}@voorbeeld.nl"


# --- de server ---


class Server:
    """`python -m app.serve` als subproces. Stoppen gaat via zijn PID (SIGTERM, dan SIGKILL)."""

    def __init__(
        self, data_dir: Path, web_dist: Path = WEB_DIST, env: dict[str, str] | None = None
    ):
        self.data_dir = Path(data_dir)
        self.web_dist = Path(web_dist)
        self.extra_env = dict(env or {})
        self.port: int | None = None
        self.https_port: int | None = None
        self.proc: subprocess.Popen | None = None
        self.log_path = self.data_dir.parent / f"{self.data_dir.name}-server.log"
        self._http: httpx.Client | None = None

    @property
    def url(self) -> str:
        assert self.port is not None, "de server is nog niet gestart"
        return f"http://127.0.0.1:{self.port}"

    @property
    def http(self) -> httpx.Client:
        if self._http is None:
            # trust_env=False: geen proxy uit de omgeving
            self._http = httpx.Client(base_url=self.url, trust_env=False, timeout=60)
        return self._http

    def start(self) -> None:
        if not (self.web_dist / "index.html").is_file():
            raise RuntimeError(
                f"Geen gebouwde web-app in {self.web_dist}: eerst `cd web && npm run build`"
            )
        self.data_dir.mkdir(parents=True, exist_ok=True)
        # Dezelfde poort na een herstart (seeded): open contexts en adressen blijven kloppen
        self.port = self.port or free_port()
        self.https_port = self.https_port or free_port()
        env = self.environment()
        log = open(self.log_path, "ab")
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "app.serve"],
                cwd=API_DIR,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        finally:
            log.close()  # het subproces heeft zijn eigen kopie
        try:
            self._wait_ready()
        except BaseException:
            self.stop()
            raise

    def environment(self) -> dict[str, str]:
        """De omgeving van de server (ook voor `python -m app.cli` naast hem, zoals media)."""
        # Niets van een PLATFORM_* uit de omgeving van de ontwikkelaar; leeg overschrijft ook
        # wat een api/.env zou zetten (database_url leeg = SQLite in de datamap)
        inherited = {k: v for k, v in os.environ.items() if not k.startswith("PLATFORM_")}
        return {
            **inherited,
            "PLATFORM_MODE": "standalone",
            "PLATFORM_DATABASE_URL": "",
            "PLATFORM_JWT_SECRET": "",
            "PLATFORM_CLUSTER_NODES": "",
            "PLATFORM_DATA_DIR": str(self.data_dir),
            "PLATFORM_WEB_DIST": str(self.web_dist),
            "PLATFORM_HOST": "127.0.0.1",
            "PLATFORM_HTTP_PORT": str(self.port),
            "PLATFORM_HTTPS_PORT": str(self.https_port),
            "PLATFORM_RATE_LIMITS": "false",
            "PLATFORM_ENVIRONMENT": "e2e",
            # De eerste beheerder zonder setup-code van de console (app/setupcode.py)
            "PLATFORM_SETUP_CODE": "uit",
            **self.extra_env,
        }

    def _wait_ready(self, seconds: float = 60) -> None:
        with httpx.Client(trust_env=False, timeout=2) as probe:
            for _ in range(int(seconds / 0.1)):
                if self.proc is not None and self.proc.poll() is not None:
                    raise RuntimeError(f"De server stopte bij het starten:\n{self.log_tail()}")
                with contextlib.suppress(httpx.HTTPError):
                    if probe.get(f"{self.url}/health").status_code == 200:
                        return
                time.sleep(0.1)
        raise RuntimeError(f"De server kwam niet op binnen {seconds} s:\n{self.log_tail()}")

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if self._http is not None:
            self._http.close()
            self._http = None
        if proc is None or proc.poll() is not None:
            return
        # Alleen dit proces, via zijn PID (nooit pkill)
        os.kill(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            os.kill(proc.pid, signal.SIGKILL)
            proc.wait(timeout=10)

    def restart(self) -> None:
        self.stop()
        self.start()

    def seeded(self, fn: Callable[[Path], Any]) -> Any:
        """Server stoppen → fn(data_dir) (schrijft rechtstreeks in SQLite) → weer starten."""
        self.stop()
        try:
            return fn(self.data_dir)
        finally:
            self.start()

    def log_tail(self, lines: int = 60) -> str:
        try:
            text = self.log_path.read_text(errors="replace")
        except OSError:
            return "(geen log)"
        return "\n".join(text.splitlines()[-lines:])

    # --- API ---

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        expect: int | tuple[int, ...] | None = None,
        **kw: Any,
    ) -> httpx.Response:
        headers = dict(kw.pop("headers", None) or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        r = self.http.request(method, path, headers=headers, **kw)
        wanted = (expect,) if isinstance(expect, int) else expect
        if wanted is not None and r.status_code not in wanted:
            raise AssertionError(f"{method} {path} gaf {r.status_code}: {r.text[:500]}")
        return r

    def token(self, account: Account) -> str:
        """Een geldig access-token voor dit account (inloggen zonder 2FA-code)."""
        if account.token is None or time.monotonic() - account.token_at > TOKEN_SECONDS:
            r = self.request(
                "POST",
                "/api/v1/auth/login",
                json={"email": account.email, "password": account.password},
                expect=200,
            )
            account.token = r.json()["access_token"]
            account.token_at = time.monotonic()
        return account.token

    def call(self, account: Account, method: str, path: str, **kw: Any) -> httpx.Response:
        return self.request(method, path, token=self.token(account), **kw)


# --- 2FA (voor tests met een eigen gebruiker per geval) ---


def totp_code(secret: str, after_step: int | None = None) -> tuple[str, int]:
    """(code, stap) voor nu. Met after_step: wacht eerst op een nieuwere stap, want de server
    neemt dezelfde stap geen tweede keer aan."""
    from app import totp

    for _ in range(int(totp.STEP / 0.2) + 10):
        step = totp.current_step()
        if after_step is None or step > after_step:
            return totp.code_at(secret, step), step
        time.sleep(0.2)
    raise AssertionError("geen nieuwe TOTP-stap")


def enable_2fa(server: Server, account: Account, token: str | None = None) -> dict[str, Any]:
    """2FA aanzetten: {"secret", "step", "recovery_codes"}."""
    token = token or server.token(account)
    secret = server.request("POST", "/api/v1/auth/2fa/setup", token=token, expect=200).json()[
        "secret"
    ]
    code, step = totp_code(secret)
    codes = server.request(
        "POST",
        "/api/v1/auth/2fa/enable",
        token=token,
        json={"code": code, "password": account.password},
        expect=200,
    ).json()["recovery_codes"]
    return {"secret": secret, "step": step, "recovery_codes": codes}


def make_admin(server: Server, email: str | None = None, name: str = "Beheerder") -> Account:
    """De eerste beheerder, zoals de echte eerste start: /auth/setup → 2FA aan (met een code
    uit app.totp) → 2FA niet meer verplicht → eigen 2FA weer uit met een herstelcode. Daarna
    logt hij in zonder code."""
    email = email or unique_email("beheer")
    body = {"email": email, "display_name": name, "password": PASSWORD}
    tokens = server.request("POST", "/api/v1/auth/setup", json=body, expect=201).json()
    token, user = tokens["access_token"], tokens["user"]
    account = Account(user["id"], user["email"], PASSWORD, name, "admin", user["root_id"])
    two = enable_2fa(server, account, token)
    server.request(
        "PUT", "/api/v1/admin/security", token=token, json={"require_2fa": False}, expect=200
    )
    server.request(
        "POST",
        "/api/v1/auth/2fa/disable",
        token=token,
        json={"code": two["recovery_codes"][0], "password": PASSWORD},
        expect=204,
    )
    account.token, account.token_at = token, time.monotonic()
    return account


def create_user(
    server: Server,
    admin: Account,
    role: str = "user",
    *,
    name: str | None = None,
    email: str | None = None,
    password: str = PASSWORD,
    quota_bytes: int | None = None,
) -> Account:
    name = name or f"Gebruiker {next(_counter)}"
    body: dict[str, Any] = {
        "email": email or unique_email(role),
        "display_name": name,
        "password": password,
        "role": role,
    }
    if quota_bytes is not None:
        body["quota_bytes"] = quota_bytes
    out = server.call(admin, "POST", "/api/v1/users", json=body, expect=201).json()
    return Account(out["id"], out["email"], password, name, role, out["root_id"])


# --- de browser ---

# Bewaking in elke context: CSP-schendingen, ontbrekende i18n-gebieden (console.error "i18n:")
# en fouten
GUARD_JS = r"""
(() => {
  const report = (kind, text) => {
    try { window.__e2eReport(kind, String(text)); } catch (e) { /* binding (nog) weg */ }
  };
  window.addEventListener("securitypolicyviolation", (e) => {
    report("csp", `${e.violatedDirective} geblokkeerd: ${e.blockedURI || "inline"} ` +
      `(${e.sourceFile || location.href}:${e.lineNumber || 0})`);
  }, true);
  const original = console.error;
  console.error = function (...args) {
    const first = args.length ? String(args[0]) : "";
    if (first.startsWith("i18n:")) {
      report("i18n", args.map((a) => String(a)).join(" ").replace(/^i18n:\s*/, ""));
    } else if (args.some((a) => a instanceof Error) || first.includes("React error")) {
      // Een foutgrens (ChunkBoundary, PageBoundary) vangt de fout en logt hem; anders ziet
      // niemand hem
      const text = args.map((a) => (a instanceof Error ? a.stack || String(a) : String(a)));
      report("fout", text.join(" "));
    }
    return original.apply(this, args);
  };
  window.addEventListener("error", (e) => {
    report("fout", `${e.message} (${e.filename || location.href}:${e.lineno || 0})`);
  });
  window.addEventListener("unhandledrejection", (e) => {
    report("fout", `onafgehandelde belofte: ${e.reason && (e.reason.stack || e.reason)}`);
  });
})();
"""


def chromium_path() -> str | None:
    """E2E_CHROMIUM, anders de Chromium van de sandbox als die er is, anders None (dan kiest
    Playwright zijn eigen, na `playwright install chromium`)."""
    configured = os.environ.get("E2E_CHROMIUM")
    if configured:
        return configured
    return str(SANDBOX_CHROMIUM) if SANDBOX_CHROMIUM.exists() else None


def launch_browser(pw: Any) -> Any:
    from playwright.sync_api import expect

    expect.set_options(timeout=15_000)  # de standaard (5 s) is krap op een drukke runner
    return launch_chromium(pw.chromium)


def launch_chromium(
    browser_type: Any, *, scrollbars: bool = False, trust: bytes | None = None
) -> Any:
    """Chromium zoals de e2e hem gebruiken. scrollbars: schuifbalken die ruimte innemen, zoals
    in Chrome op een desktop en in Lighthouse (Playwright verbergt ze standaard,
    --hide-scrollbars). trust: een zelfgetekend certificaat (PEM) dat deze Chromium vertrouwt;
    zie trusting_browser."""
    # Zonder --no-proxy-server gaat Chromium via de proxy van de sandbox, ook voor 127.0.0.1
    args = ["--no-proxy-server"]
    if trust is not None:
        args.append(f"--ignore-certificate-errors-spki-list={spki_pin(trust)}")
    return browser_type.launch(
        executable_path=chromium_path(),
        args=args,
        headless=os.environ.get("E2E_HEADED") != "1",
        ignore_default_args=["--hide-scrollbars"] if scrollbars else None,
    )


def spki_pin(cert_pem: bytes) -> str:
    """De sha256 van de publieke sleutel (SubjectPublicKeyInfo) van het certificaat, in base64:
    de vorm die Chromium in --ignore-certificate-errors-spki-list verwacht."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = x509.load_pem_x509_certificate(cert_pem).public_key()
    der = key.public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(hashlib.sha256(der).digest()).decode()


def trusting_browser(browser: Any, cert_pem: bytes) -> Any:
    """Een eigen Chromium (naast browser, van hetzelfde type) die het zelfgetekende certificaat
    van de testserver vertrouwt, zoals een echte browser het certificaat van Let's Encrypt
    vertrouwt. Een context daarop heeft geen ignore_https_errors nodig, en gebruikt het ook
    niet. De test sluit hem zelf, na Browsers.close_all().

    Met ignore_https_errors ziet Chromium op elke nieuwe verbinding eerst een
    certificaatfout; DevTools staat hem toe en het verzoek begint opnieuw (na 32 herstarts
    geeft Chromium het op met net::ERR_TOO_MANY_RETRIES). De socket pool geeft de fout van een
    verbinding aan het wachtende verzoek met de hoogste prioriteit, ook als die verbinding voor
    een ander verzoek werd geopend (late binding): in de echte https-test kreeg een stylesheet
    na Sluiten zo tot 14 fouten na elkaar, en met trage handshakes haalt één stylesheet de 32
    (test_harnas_https.py). Vermoedelijk was dat de oorzaak van "Unable to preload CSS for …"
    in CI (job office, op 1a6dac0, Chrome Headless Shell 156), maar bewezen is het niet
    (docs/fase-4/o1.md). Hier is het certificaat gewoon geldig: geen fout, geen herstart.
    test_harnas_https.py controleert dat."""
    return launch_chromium(browser.browser_type, trust=cert_pem)


class Guard:
    """Wat de bewaking in één context zag. De bewaking draait ook in iframes; een melding
    noemt het adres van de frame waar hij vandaan kwam.

    office_frames="record" (alleen voor tests met de echte DS, marker office_real): meldingen
    uit frames onder /office/ (de editor van OnlyOffice zelf) komen in office_records en laten
    de test niet falen; de fixture schrijft ze als bijlage. Standaard ("fail") faalt alles,
    ook met de nep-DS."""

    def __init__(self, office_frames: str = "fail") -> None:
        if office_frames not in ("fail", "record"):
            raise ValueError(f"office_frames: fail of record, niet {office_frames!r}")
        self.problems: list[str] = []
        self.office_frames = office_frames
        self.office_records: list[str] = []
        # Uitleg bij een probleem, geen probleem zelf: de laatste mislukte verzoeken.
        # Browsers.close zet ze onder de problemen, alleen als die er al zijn; zo zegt een fout
        # als "Unable to preload CSS" in CI ook wat het netwerk zag (bijvoorbeeld
        # net::ERR_TOO_MANY_RETRIES, een reset of een afgebroken stylesheet).
        self.failed_requests: collections.deque[str] = collections.deque(maxlen=50)

    def attach(self, context: Any) -> None:
        context.expose_binding("__e2eReport", self._report)
        context.add_init_script(GUARD_JS)
        context.on("requestfailed", self._request_failed)

    def _request_failed(self, request: Any) -> None:
        with contextlib.suppress(Exception):
            failure = request.failure or "?"
            # net::ERR_ABORTED geeft elke navigatie en elke gesloten iframe; alleen bij een
            # stylesheet hoort hij bij een melding van Vite
            if failure != "net::ERR_ABORTED" or request.resource_type == "stylesheet":
                self.failed_requests.append(f"{request.method} {request.url} {failure}")

    def _report(self, source: dict, kind: str, text: str) -> None:
        where = "?"
        for name in ("frame", "page"):
            origin = source.get(name)
            if origin is not None:
                with contextlib.suppress(Exception):
                    where = origin.url
                break
        line = f"{kind}: {text} [{where}]"
        if self.office_frames == "record" and urlsplit(where).path.startswith("/office/"):
            self.office_records.append(line)
        else:
            self.problems.append(line)

    def take(self) -> list[str]:
        """De problemen tot nu toe, en daarna weer leeg (voor een test die er een verwacht)."""
        problems, self.problems = self.problems, []
        return problems


def intercept_file_chooser(page: Any) -> None:
    """Elke pagina onderschept de bestandskiezer vanaf het begin (een vaste luisteraar).
    expect_file_chooser zet dat anders pas aan bij zijn eerste luisteraar en wacht er niet op:
    de toets of klik erna kwam soms eerder in de renderer aan (in het protocol het antwoord op
    de toets vóór dat op Page.setInterceptFileChooserDialog). Dan opende de kiezer niet
    onderschept en kwam er nooit een filechooser (U in Versies…, ±1 op 6 op een drukke pagina).
    Nu staat het al aan voordat een test iets doet, en zet expect_file_chooser het niet meer aan
    en uit."""
    page.on("filechooser", lambda _chooser: None)


class Browsers:
    """Contexts op de testserver, elk met bewaking. close_all() geeft de problemen terug."""

    def __init__(self, browser: Any, server: Server, office_frames: str = "fail"):
        self.browser = browser
        self.server = server
        self.office_frames = office_frames
        self._open: list[tuple[Any, Guard]] = []
        self.office_records: list[str] = []

    def new_context(self, **options: Any) -> Any:
        opts = {
            "base_url": self.server.url,
            "locale": "nl-NL",
            "timezone_id": "Europe/Amsterdam",
            "viewport": {"width": 1280, "height": 800},
            **options,
        }
        context = self.browser.new_context(**opts)
        context.set_default_timeout(20_000)
        guard = Guard(self.office_frames)
        guard.attach(context)
        context.on("page", intercept_file_chooser)
        self._open.append((context, guard))
        return context

    def guard(self, context: Any) -> Guard:
        for ctx, guard in self._open:
            if ctx is context:
                return guard
        raise KeyError("onbekende context")

    def context_as(self, account: Account, **options: Any) -> Any:
        """Een context die als account is ingelogd: inloggen via context.request, zodat het
        refresh-cookie in de context zit (geen 2FA-code; die staat hier uit)."""
        context = self.new_context(**options)
        r = context.request.post(
            f"{self.server.url}/api/v1/auth/login",
            data={"email": account.email, "password": account.password},
        )
        if not r.ok:
            raise AssertionError(f"inloggen als {account.email} gaf {r.status}: {r.text()}")
        return context

    def close(self, context: Any) -> list[str]:
        for i, (ctx, guard) in enumerate(self._open):
            if ctx is context:
                del self._open[i]
                with contextlib.suppress(Exception):
                    ctx.close()
                self.office_records.extend(guard.office_records)
                problems = guard.take()
                if problems:
                    problems += [f"mislukt verzoek: {line}" for line in guard.failed_requests]
                return problems
        return []

    def screenshots(self, out: Path, prefix: str) -> list[Path]:
        """Een schermafdruk van elke open pagina (bij een fout, als bijlage)."""
        written: list[Path] = []
        out.mkdir(parents=True, exist_ok=True)
        for n, (ctx, _guard) in enumerate(self._open):
            for m, page in enumerate(ctx.pages):
                path = out / f"{prefix}-{n}-{m}.png"
                with contextlib.suppress(Exception):
                    page.screenshot(path=str(path), full_page=False, timeout=10_000)
                    written.append(path)
        return written

    def close_all(self) -> list[str]:
        problems: list[str] = []
        for ctx, _guard in list(self._open):
            problems.extend(self.close(ctx))
        return problems


# --- meten (gedeeld door e2e/perf) ---


def cdp_profile(
    context: Any,
    page: Any,
    *,
    latency_ms: float,
    down_mbit: float,
    up_mbit: float | None = None,
    cpu: float = 1,
) -> dict[str, Any]:
    """Netwerk- en CPU-vertraging via CDP. Geeft terug wat er echt is ingesteld."""
    session = context.new_cdp_session(page)
    session.send("Network.enable")
    up = down_mbit if up_mbit is None else up_mbit
    applied: dict[str, Any] = {"latency_ms": latency_ms, "down_mbit": down_mbit, "up_mbit": up}
    try:
        session.send(
            "Network.emulateNetworkConditions",
            {
                "offline": False,
                "latency": latency_ms,
                "downloadThroughput": down_mbit * 1_000_000 / 8,
                "uploadThroughput": up * 1_000_000 / 8,
            },
        )
        applied["network"] = True
    except Exception as e:  # noqa: BLE001 - een Chromium zonder dit commando meet toch
        applied["network"] = f"niet ingesteld: {e}"
    session.send("Emulation.setCPUThrottlingRate", {"rate": cpu})
    applied["cpu"] = cpu
    applied["session"] = session
    return applied


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank: bij 5 waarden is p95 de hoogste."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def median(values: list[float]) -> float | None:
    return statistics.median(values) if values else None


def report_only() -> bool:
    """E2E_PERF_REPORT_ONLY=1: meten en rapporteren, nooit falen op een poort (CI)."""
    return os.environ.get("E2E_PERF_REPORT_ONLY") == "1"


def write_result(name: str, result: dict[str, Any]) -> Path | None:
    """Naar $E2E_PERF_OUT/<name>.json als die map is opgegeven."""
    import json

    out = os.environ.get("E2E_PERF_OUT")
    if not out:
        return None
    path = Path(out) / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return path


@dataclass
class PerfData:
    """Wat de metingen gebruiken: een eigenaar met een map van n bestanden en een publieke link."""

    owner: Account
    folder_id: str
    public_url: str
    blobs: list[str]
    n: int


def prepare_perf(server: Server, admin: Account, n: int = 10_000, blobs: int = 2000) -> PerfData:
    import seed

    owner = create_user(server, admin, name="Prestatie")

    def fill(data_dir: Path) -> tuple[str, str, list[str]]:
        shas = seed.make_blobs(data_dir, blobs)
        folder = seed.seed_folder(data_dir, owner, n, shas, name=f"{n} bestanden")
        url = seed.seed_public(data_dir, owner, shas)
        return folder, url, shas

    folder, url, shas = server.seeded(fill)
    return PerfData(owner, folder, url, shas, n)


@contextlib.contextmanager
def standalone() -> Iterator[tuple[Server, Account, Browsers]]:
    """Voor de meetscripts buiten pytest: een eigen server, beheerder en browser."""
    from playwright.sync_api import sync_playwright

    keep = os.environ.get("E2E_KEEP_DATA") == "1"
    base = Path(tempfile.mkdtemp(prefix="platform-e2e-"))
    server = Server(base / "data")
    try:
        server.start()
        admin = make_admin(server)
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            browsers = Browsers(browser, server)
            try:
                yield server, admin, browsers
            finally:
                browsers.close_all()
                browser.close()
    finally:
        server.stop()
        if keep:
            print(f"Data bewaard in {base}", file=sys.stderr)
        else:
            shutil.rmtree(base, ignore_errors=True)


# --- fixtures ---


def pytest_configure(config: pytest.Config) -> None:
    # Ook geregistreerd in pytest.ini; hier voor wie e2e met een andere ini draait
    config.addinivalue_line(
        "markers", "perf: prestatiemeting (e2e/perf); overslaan met -m 'not perf'"
    )
    config.addinivalue_line("markers", "office: e2e van office met de nep-DS")
    config.addinivalue_line("markers", "office_real: e2e met de echte DS (E2E_REAL_DS)")
    config.addinivalue_line("markers", "media: e2e van media met de lokale worker en ffmpeg")
    config.addinivalue_line("markers", "media_perf: prestatiemeting van media (rapport)")
    config.addinivalue_line("markers", "provider_real: tegen de echte metadata-providers")
    config.addinivalue_line("markers", "zoek: e2e van zoeken en foto's (fase 6)")
    config.addinivalue_line("markers", "ocr: met echte tesseract (fase 6, job ocr)")


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("platform") / "data")
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="session")
def admin(server: Server) -> Account:
    return make_admin(server)


@pytest.fixture
def user_factory(server: Server, admin: Account) -> Callable[..., Account]:
    """user_factory(role="user", name=None, ...) → een nieuw Account (via POST /users)."""

    def make(role: str = "user", **kw: Any) -> Account:
        return create_user(server, admin, role, **kw)

    return make


@pytest.fixture(scope="session")
def pw() -> Iterator[Any]:
    """Eén Playwright per sessie: de browser van de e2e en die van media (andere vlaggen)
    starten er allebei uit."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def browser(pw: Any) -> Iterator[Any]:
    b = launch_browser(pw)
    try:
        yield b
    finally:
        b.close()


@pytest.fixture
def browsers(browser: Any, server: Server) -> Iterator[Browsers]:
    b = Browsers(browser, server)
    yield b
    problems = b.close_all()
    if problems:
        pytest.fail("Problemen in de browser:\n" + "\n".join(problems), pytrace=False)


@pytest.fixture
def new_context(browsers: Browsers) -> Callable[..., Any]:
    """new_context(**opties) → een nieuwe, niet ingelogde context (nl-NL, 1280×800)."""
    return browsers.new_context


@pytest.fixture
def context_as(browsers: Browsers) -> Callable[..., Any]:
    """context_as(account, **opties) → een context die als dat account is ingelogd."""
    return browsers.context_as


@pytest.fixture
def page(new_context: Callable[..., Any]) -> Any:
    return new_context().new_page()


@pytest.fixture
def seeded(server: Server) -> Callable[[Callable[[Path], Any]], Any]:
    """seeded(fn): server stoppen → fn(data_dir) → weer starten; geeft terug wat fn gaf."""
    return server.seeded


@pytest.fixture(scope="session")
def perf_data(server: Server, admin: Account) -> PerfData:
    return prepare_perf(server, admin)


# --- office (fase 4, O0-e2e; zie docs/fase-4/e2e.md) ---


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Any:
    # De uitslag per fase aan het item, zodat een fixture bij het opruimen weet of de test
    # faalde (voor schermafdrukken)
    report = yield
    setattr(item, f"rep_{report.when}", report)
    return report


def artifacts_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """$E2E_ARTIFACTS (CI uploadt die map bij een fout), anders een map onder de basetemp."""
    configured = os.environ.get("E2E_ARTIFACTS")
    out = Path(configured) if configured else tmp_path_factory.getbasetemp() / "artefacten"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _failed(request: pytest.FixtureRequest) -> bool:
    report = getattr(request.node, "rep_call", None)
    return report is not None and report.failed


def _browsers_teardown(request: pytest.FixtureRequest, browsers: Browsers, out: Path) -> list[str]:
    """Schermafdrukken bij een fout, de meldingen uit DS als bijlage, en de problemen van de
    bewaking (office en media)."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", request.node.name)[:80]
    if _failed(request):
        for path in browsers.screenshots(out, name):
            print(f"schermafdruk: {path}", file=sys.stderr)
    problems = browsers.close_all()
    if browsers.office_records:
        path = out / f"{name}-office-frames.txt"
        path.write_text("\n".join(browsers.office_records) + "\n")
        print(f"meldingen uit de editor van DS: {path}", file=sys.stderr)
    return problems


@pytest.fixture(scope="session")
def office(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """De nep-DS als proces, een DocStub en een eigen Server met office aan (§3.6)."""
    from office_harness import start_fake_office

    o = start_fake_office(tmp_path_factory.mktemp("office"))
    try:
        yield o
    finally:
        o.stop()


@pytest.fixture(scope="session")
def real_office(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """Een eigen Server tegen de echte DS in E2E_REAL_DS (job office, §4.5). Het geheim komt
    uit het bestand E2E_REAL_DS_SECRET_FILE (nooit uit de omgeving zelf). Zonder E2E_REAL_DS
    wordt de test overgeslagen."""
    url = os.environ.get("E2E_REAL_DS")
    if not url:
        pytest.skip("geen echte DS (E2E_REAL_DS staat niet; zie docs/fase-4/e2e.md)")
    secret_file = os.environ.get("E2E_REAL_DS_SECRET_FILE")
    if not secret_file or not Path(secret_file).is_file():
        pytest.fail("E2E_REAL_DS staat, maar E2E_REAL_DS_SECRET_FILE wijst niet naar een bestand")
    secret = Path(secret_file).read_text().strip()
    from office_harness import start_real_office

    o = start_real_office(tmp_path_factory.mktemp("office-echt"), url, secret)
    try:
        yield o
    finally:
        o.stop()


@pytest.fixture
def office_browsers(
    browser: Any,
    office: Any,
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Browsers]:
    """Contexts op de server van office (nep-DS). Elke melding, ook uit de editor, laat de
    test falen."""
    b = Browsers(browser, office.server)
    yield b
    problems = _browsers_teardown(request, b, artifacts_dir(tmp_path_factory))
    if problems:
        pytest.fail("Problemen in de browser:\n" + "\n".join(problems), pytrace=False)


@pytest.fixture
def real_browsers(
    browser: Any,
    real_office: Any,
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Browsers]:
    """Contexts op de server van de echte DS. Meldingen uit frames onder /office/ worden
    bewaard (bijlage), niet als fout geteld; al het andere faalt zoals altijd."""
    b = Browsers(browser, real_office.server, office_frames="record")
    yield b
    problems = _browsers_teardown(request, b, artifacts_dir(tmp_path_factory))
    if problems:
        pytest.fail("Problemen in de browser:\n" + "\n".join(problems), pytrace=False)


# --- media (fase 5, M0-e2e; zie docs/fase-5/e2e.md) ---


def _media_kind(item: pytest.Item) -> str | None:
    """media_perf, media, of None voor een test zonder media."""
    for name in ("media_perf", "media"):
        if item.get_closest_marker(name) is not None:
            return name
    return None


@pytest.fixture(autouse=True)
def media_deadline(request: pytest.FixtureRequest) -> Iterator[Any]:
    """Elke mediatest een eigen deadline (§4.2: 90 s, 300 s voor media_perf). Verloopt hij,
    dan een dump van alle draden, de app en de worker weg op pid, en de test faalt."""
    kind = _media_kind(request.node)
    if kind is None:
        yield None
        return
    from media_harness import DEADLINE_PERF_S, DEADLINE_S, Deadline

    seconds = DEADLINE_PERF_S if kind == "media_perf" else DEADLINE_S
    deadline = Deadline(seconds).start()
    yield deadline
    deadline.cancel()
    if deadline.expired:
        stopped = ", ".join(deadline.stopped) or "niets"
        pytest.fail(
            f"De deadline van {seconds:.0f} s verliep. Op pid gestopt: {stopped}.\n{deadline.dump}",
            pytrace=False,
        )


@pytest.fixture(scope="session")
def fake_providers(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """De nep-providers (TMDB, plaatjes, MusicBrainz, CAA) als proces op 127.0.0.1 (§3.6)."""
    from media_harness import start_fake_providers

    fake = start_fake_providers(tmp_path_factory.mktemp("nep-providers"))
    try:
        yield fake
    finally:
        fake.stop()


@pytest.fixture(scope="session")
def media_app(tmp_path_factory: pytest.TempPathFactory, fake_providers: Any) -> Iterator[Any]:
    """Een eigen Server met media aan en de lokale worker (§3.6), voor de hele sessie."""
    from tests.media import fixtures

    if not fixtures.available():
        pytest.skip("geen ffmpeg en ffprobe: de fixtures en de lokale worker hebben ze nodig")
    from media_harness import start_media

    app = start_media(tmp_path_factory.mktemp("media"), fake_providers)
    try:
        yield app
    finally:
        left = app.stop()
        if left:
            print(f"na het stoppen van media op pid weggehaald: {left}", file=sys.stderr)


@pytest.fixture
def media(media_app: Any, request: pytest.FixtureRequest) -> Any:
    """De app van media voor deze test: weer gestart na een deadline, en voor media_perf de
    worker op 3 cores (taskset -c 0-2, regel 14)."""
    from media_harness import PERF_CPUS

    media_app.ensure_running()
    media_app.pin(PERF_CPUS if _media_kind(request.node) == "media_perf" else None)
    return media_app


@pytest.fixture
def ffmpeg_count(media: Any) -> Iterator[Any]:
    """Een draad telt elke 0,5 s ffmpeg en ffprobe in de boom van de app; de test faalt bij
    een vierde tegelijk, en als er na de test (na hooguit 15 s) nog een is (regel 13)."""
    from media_harness import FfmpegWatch

    watch = FfmpegWatch(
        lambda: [pid] if (pid := media.pid) else [],
        cpus=lambda: media.cpus,
        pinned=media.worker_pid,
    )
    watch.start()
    yield watch
    watch.stop()
    left = watch.wait_zero()
    killed = watch.kill_left() if left else []
    problems = []
    if watch.over:
        problems.append("Meer dan 3 ffmpeg tegelijk (regel 13):\n" + "\n".join(watch.over))
    if watch.affinity:
        problems.append("ffmpeg buiten de cores van de worker: " + ", ".join(watch.affinity))
    if left:
        problems.append(f"Na de test nog {len(left)} ffmpeg; op pid gestopt: {killed}")
    if problems:
        pytest.fail("\n".join(problems), pytrace=False)


@pytest.fixture(scope="session")
def media_browser(pw: Any) -> Iterator[Any]:
    """Chromium met --autoplay-policy=no-user-gesture-required (§3.6)."""
    from media_harness import launch_media_browser

    b = launch_media_browser(pw)
    try:
        yield b
    finally:
        b.close()


@pytest.fixture
def media_browsers(
    media_browser: Any,
    media: Any,
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Any]:
    """Contexts op de app van media, met de bewaking en FRAME_JS; voor media_perf 40 Mbit/s
    en 20 ms op elke pagina (CDP)."""
    from media_harness import MediaBrowsers

    b = MediaBrowsers(media_browser, media.server, perf=_media_kind(request.node) == "media_perf")
    yield b
    problems = _browsers_teardown(request, b, artifacts_dir(tmp_path_factory))
    if problems:
        pytest.fail("Problemen in de browser:\n" + "\n".join(problems), pytrace=False)


# --- zoeken (fase 6, Z0-e2e; zie docs/fase-6/z0-e2e.md) ---


@pytest.fixture(scope="session")
def zoek_wereld(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Any]:
    """Een eigen Server met de wereld van §4.2 (api/tests/search/wereld.py) en een Account per
    persoon, voor de hele sessie. Wie de wereld verandert (wereld.intrekken, wereld.verhuis),
    start zijn eigen met search_harness.start_wereld."""
    from search_harness import start_wereld

    app = start_wereld(tmp_path_factory.mktemp("zoek-wereld"))
    try:
        yield app
    finally:
        app.stop()


@pytest.fixture
def zoek_browsers(
    browser: Any,
    zoek_wereld: Any,
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Browsers]:
    """Contexts op de server van de wereld; elke melding laat de test falen."""
    b = Browsers(browser, zoek_wereld.server)
    yield b
    problems = _browsers_teardown(request, b, artifacts_dir(tmp_path_factory))
    if problems:
        pytest.fail("Problemen in de browser:\n" + "\n".join(problems), pytrace=False)


# Jonas 8-12: Tools is één link in de balk; deze tools staan op /tools als tabbladen
TOOL_TABS = {"QR-codes", "Netwerk", "OPNsense", "Op afstand", "Toestel zoeken", "VaultX"}
TOOL_TABS |= {"Websites", "Webscraper"}


def menu_link(page: Any, name: str) -> Any:
    """Een link uit het hoofdmenu. Sinds 7-12 staat het menu per categorie (ui/NavGroup.tsx):
    zit de link in een groep, dan klapt dit die groep eerst open (een groep met één
    onderdeel is gewoon een link). Eerst wacht dit tot het menu stilstaat: wat plugins
    toevoegen (Dashboard, Agenda) maakt van een losse link soms pas later een groep. Een tool
    (TOOL_TABS): via de link Tools, dan het tabblad met die naam."""
    if name in TOOL_TABS:
        page.locator("#hoofdmenu").get_by_role("link", name="Tools", exact=True).click()
        tabs = page.get_by_role("navigation", name="Tools", exact=True)
        return tabs.get_by_role("link", name=name, exact=True)
    exact = re.compile(rf"^{re.escape(name)}$")
    nav = page.locator("#hoofdmenu")
    nav.locator("a").filter(has_text=exact).first.wait_for(state="attached")
    last, same = "", 0
    for _ in range(60):
        now = nav.inner_html()
        same = same + 1 if now == last else 0
        if same >= 3:
            break
        last = now
        page.wait_for_timeout(100)
    group = nav.locator(".nav-group").filter(has=page.locator("a").filter(has_text=exact))
    if group.count():
        button = group.first.locator("button.nav-group-button")
        if button.get_attribute("aria-expanded") != "true":
            button.click()
    return page.get_by_role("navigation", name="Hoofdmenu").get_by_role(
        "link", name=name, exact=True
    )


def account_item(page: Any, name: str) -> Any:
    """Een onderdeel van het accountmenu rechtsboven (opent het menu eerst). Sinds de
    tabbladbalk (testronde 8/12) staan Beheer en Apps daar, niet meer in het hoofdmenu."""
    page.locator("header.topbar > .menu-button").click()
    return page.get_by_role("menu").get_by_role("menuitem", name=name, exact=True)


def shared_link(page: Any) -> Any:
    """De link naar Gedeeld met mij. Sinds 7-12 een tabblad van Bestanden (bovenaan Mijn
    bestanden, Gedeeld met mij en Gedeeld door mij), geen onderdeel van het hoofdmenu meer;
    alleen een gast heeft het nog in het menu. Staan de tabbladen er niet, dan eerst via het
    menu naar Bestanden."""
    tabs = page.get_by_role("navigation", name="Bestanden", exact=True)
    if not tabs.count():
        menu_link(page, "Bestanden").click()
    return tabs.get_by_role("link", name="Gedeeld met mij", exact=True)
