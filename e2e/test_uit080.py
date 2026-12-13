"""Met de analyse uit is golf 6 onzichtbaar in de web (fase 6, de samenvoeging van golf 6): elke
pagina ziet er voor Eva, de gast Gijs, de beheerder Jonas en wie niet is ingelogd uit zoals met de
web van 0.8.0, en vraagt dezelfde routes van de API.

De wandeling: een eigen app zonder PLATFORM_ANALYSE_ENABLED (zoals 0.8.0), met Eva's foto, een
PDF, een map, een album en een persoon (zoals api/tests/uit080/wandel.py). Per wie, per pagina
(elke route van de web, elke tab van /beheer, /zoeken met en zonder vraag en in de stand beeld,
de viewer met het infopaneel): de toegankelijkheidsboom van de pagina (aria_snapshot, met alle
knoppen, vinkjes, koppen en teksten) en de routes van de API die de pagina vroeg (methode en pad,
zonder de stroom /api/v1/events). Dat vergelijkt de test met uit080_web.json: dezelfde wandeling
met de web van 0.8.0 (`3fca440`) op deze app. De API zelf antwoordt met de analyse uit als 0.8.0
(api/tests/uit080/test_wandeling.py); zo blijft over wat de web van golf 6 zou tonen of vragen.

Wat per run verschilt, is gelijkgemaakt: ids, getallen, maanden en dagen (de datum van de
upload) en "… geleden". De bewaking van de browser (CSP, i18n, fouten) staat aan zoals overal.

Elke boom en elke titel is gelijk aan die van 0.8.0, op precies ANDERS, ERIN en MENU_082 na: wat
0.8.1 (I2) met de analyse uit bewust anders toont (de zinnen dat gezichten en zoeken op beeld
uitstaan, en op /account de link naar /over), en de link Dubbel in het hoofdmenu van 0.8.2. De
routes ook, op precies ERBIJ na: daar vraagt de web van golf 6 twee routes die 0.8.0 al had, en
toont er niets van (zie ERBIJ). Tot slot /over zelf, voor de gast
Gijs met de analyse uit: de bronnen van de kaart en de modellen, zonder een vraag aan de API
buiten die van de schil.

De boom is het formaat van aria_snapshot van Playwright (opgenomen met 1.65.2: rollen, namen,
[level], [checked], [selected], [disabled], [pressed] en /url). Verandert een nieuwe Playwright
dat formaat, dan verschilt elke pagina, ook die van 0.8.0: neem dan opnieuw op. Opnieuw opnemen
(alleen met de web van 0.8.0, nooit met die van nu):

    git archive 3fca440 web | tar -x -C /tmp/w080 && ln -s "$PWD/web/node_modules" /tmp/w080/web/
    (cd /tmp/w080/web && npx vite build)
    cd api && E2E_WEB_DIST=/tmp/w080/web/dist E2E_UIT080_OPNEMEN=1 \\
        uv run --with playwright python -m pytest ../e2e/test_uit080.py
"""

from __future__ import annotations

import difflib
import io
import json
import os
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Locator, Page, expect

from conftest import (
    WEB_DIST,
    Account,
    Browsers,
    Server,
    _browsers_teardown,
    artifacts_dir,
    create_user,
    make_admin,
)

API = "/api/v1"
OPNAME = Path(__file__).with_name("uit080_web.json")
OPNEMEN = os.environ.get("E2E_UIT080_OPNEMEN") == "1"
WIE = ("niemand", "eva", "gijs", "jonas")
# De pagina's; {map}, {album} en {persoon} uit de wereld
PAGINAS = (
    "/",
    "/map/{map}",
    "/zoeken",
    "/zoeken?q=strand",
    "/zoeken?q=strand&mode=image",
    "/gedeeld",
    "/gedeeld/door-mij",
    "/prullenbak",
    "/fotos",
    "/albums",
    "/album/{album}",
    "/fotos/kaart",
    "/fotos/personen",
    "/fotos/personen/{persoon}",
    "/dubbel",
    "/beheer",
    "/beheer/gebruikers",
    "/beheer/opslag",
    "/beheer/taken",
    "/beheer/groepen",
    "/beheer/beveiliging",
    "/beheer/office",
    "/beheer/media",
    "/beheer/zoeken",
    "/account",
    "/media",
    "/muziek",
    "/bestaat-niet",
)
VIEWER = "/fotos (viewer, i)"
BEELD = "GET /api/v#/photos/beeld"
INSTELLINGEN = "GET /api/v#/me/photo-settings"
# Wat de web van golf 6 met de analyse uit meer vraagt dan die van 0.8.0, per pagina, precies. Het
# zijn routes van 0.8.0 die hetzelfde antwoorden (api/tests/uit080): zoeken op beeld (X3b) vraagt
# GET /photos/beeld, de stub van Z0b, die met de analyse uit 501 not_built("X3") geeft en de
# schakelaar en het raster verbergt; gezichten (X2b) lezen faces_available uit
# GET /me/photo-settings, dat met de analyse uit false is. Geen van beide toont iets: de bomen zijn
# gelijk. ANTWOORD zegt wat die routes in deze wandeling antwoorden.
APPS = "GET /api/v#/account/app-passwords"
ERBIJ: dict[str, list[str]] = {
    "eva /account": [BEELD, APPS],
    "jonas /account": [BEELD, APPS],
    f"eva {VIEWER}": [INSTELLINGEN, BEELD],
    "eva /fotos/personen": [INSTELLINGEN],
    "eva /fotos/personen/{persoon}": [INSTELLINGEN],
    "jonas /fotos/personen": [INSTELLINGEN],
    "eva /zoeken?q=strand&mode=image": [BEELD],
    "gijs /zoeken?q=strand&mode=image": [BEELD],
    "jonas /zoeken?q=strand&mode=image": [BEELD],
}
# Inloggen via Authentik (OpenID Connect): het inlogscherm vraagt GET /auth/oidc (of er een knop
# moet staan; zonder instelling niet), dus elke pagina van wie niet is ingelogd; /beheer/beveiliging
# leest de instelling met GET /admin/oidc en toont het blok erboven (OIDC_ERIN)
OIDC = "GET /api/v#/auth/oidc"
OIDC_BEHEER = "GET /api/v#/admin/oidc"
for _pad in PAGINAS:
    ERBIJ.setdefault(f"niemand {_pad}", []).append(OIDC)
ERBIJ.setdefault("jonas /beheer/beveiliging", []).append(OIDC_BEHEER)
# /account vraagt of het account aan Authentik hangt (koppelen gebeurt nooit vanzelf); met SSO uit
# toont het niets
OIDC_LINK = "GET /api/v#/auth/oidc/link"
for _wie in ("eva", "gijs", "jonas"):
    ERBIJ.setdefault(f"{_wie} /account", []).append(OIDC_LINK)
ANTWOORD = {
    BEELD: {501},
    INSTELLINGEN: {200},
    APPS: {200},
    OIDC: {200},
    OIDC_BEHEER: {200},
    OIDC_LINK: {200},
}
# Wat de web van 0.8.1 (I2) met de analyse uit anders toont dan die van 0.8.0, per pagina, precies:
# (regel van 0.8.0, regel van nu). Gezichten en zoeken op beeld zeggen dat ze op deze server niet
# draaien, en op /beheer waar de beheerder ziet waarom, in plaats van "komt later"
# (web/src/i18n/areas/beeld.nl.ts, search.nl.ts en photos_faces.nl.ts; review I2, V2 en U2). Elke
# regel van 0.8.0 staat precies één keer in zijn boom.
LATER_080 = "  - paragraph: Zoeken op beeld komt in een volgende versie."
LATER = "  - paragraph: Zoeken op beeld staat uit op deze server. De beheerder kan het aanzetten."
UIT_BEHEER = (
    "draait niet op deze server: de analyse staat uit, of is niet helemaal geïnstalleerd. Waarom "
    "staat in de eindtekst van het installatiescript, bij Gezichten (de container analyse). Stond "
    "daar ANALYSE=uit, draai het script dan opnieuw met ANALYSE=aan; daarna zet ieder het zelf aan "
    "bij Account → Foto's. Zie docs/runbooks/analyse.md."
)
# Wat de web van 0.8.3 anders toont: in Bestanden is de knop Nieuwe map het menu Nieuw, ook zonder
# office (Map en Tekstbestand; web/src/office/newItems.ts)
NIEUWE_MAP_080 = '    - button "Nieuwe map"'
NIEUW = '    - button "Nieuw"'
ANDERS: dict[str, list[tuple[str, str]]] = {
    "eva /": [(NIEUWE_MAP_080, NIEUW)],
    "eva /map/{map}": [(NIEUWE_MAP_080, NIEUW)],
    "jonas /": [(NIEUWE_MAP_080, NIEUW)],
    "eva /zoeken?q=strand&mode=image": [(LATER_080, LATER)],
    "gijs /zoeken?q=strand&mode=image": [(LATER_080, LATER)],
    "jonas /zoeken?q=strand&mode=image": [(LATER_080, LATER)],
    "jonas /beheer/zoeken": [
        (
            "    - paragraph: Gezichten herkennen komt later in fase #.",
            f'    - paragraph: "Gezichten herkennen {UIT_BEHEER}"',
        ),
        (
            "    - paragraph: Zoeken op beeld komt later in fase #.",
            f'    - paragraph: "Zoeken op beeld {UIT_BEHEER}"',
        ),
    ],
}
# Wat de web van 0.8.1 (I2) erbij toont, per pagina: (de regel waar het vóór staat, de regels).
# /account: onderaan, na Apparaten en sessies, de link naar /over (Keuze 29 en K1-13), voor
# iedereen die is ingelogd, met de analyse aan of uit (web/src/Account.tsx).
OVER = [
    '  - region "Over dit platform":',
    '    - heading "Over dit platform" [level=#]',
    "    - paragraph:",
    '      - link "Bronnen en licenties":',
    "        - /url: /over",
    # Fase 11: de downloadpagina van de client-apps (web/src/Account.tsx)
    "    - paragraph:",
    '      - link "Apps voor je tv en telefoon":',
    "        - /url: /apps",
]
# Het blok "Inloggen via Authentik" op /beheer/beveiliging, vóór HTTPS (web/src/admin/SsoBlock.tsx)
OIDC_ERIN = [
    "  - 'region \"Inloggen via Authentik: Uit\"':",
    "    - 'heading \"Inloggen via Authentik: Uit\" [level=#]'",
    (
        '    - paragraph: "Naast het eigen wachtwoord: een knop op het inlogscherm die via '
        "Authentik (of een andere OpenID Connect-provider) inlogt. Maak in Authentik een "
        "OAuth#/OpenID-provider (vertrouwelijk, met de redirect-URI hieronder) en een "
        'applicatie, en vul de gegevens hier in."'
    ),
    "    - paragraph:",
    '      - text: "Redirect-URI voor Authentik:"',
    "      - code: http://#.#.#.#:#/api/v#/auth/oidc/callback",
    "    - text: Issuer van de provider",
    '    - textbox "Issuer van de provider"',
    '    - text: "In Authentik: de “OpenID Configuration Issuer” van de provider. Client-ID"',
    '    - textbox "Client-ID"',
    "    - text: Client-geheim",
    '    - textbox "Client-geheim"',
    "    - text: Tekst op de knop (“Inloggen met …”)",
    '    - textbox "Tekst op de knop (“Inloggen met …”)": Authentik',
    '    - text: "Alleen voor deze groep (leeg: iedereen in Authentik)"',
    "    - 'textbox \"Alleen voor deze groep (leeg: iedereen in Authentik)\"'",
    (
        '    - text: "De naam van een groep in Authentik; de claim “groups” moet hem '
        'bevatten. Adres van het platform (leeg: zoals de server het ziet)"'
    ),
    "    - 'textbox \"Adres van het platform (leeg: zoals de server het ziet)\"'",
    "    - text: Nodig achter een proxy met een ander adres, bijv. https://media.jbogaert.be.",
    '    - checkbox "Nieuwe accounts aanmaken bij de eerste login (als gewone gebruiker)"',
    "    - text: Nieuwe accounts aanmaken bij de eerste login (als gewone gebruiker)",
    (
        '    - checkbox "E-mailadres van de provider vertrouwen, ook als het niet als '
        'geverifieerd is gemarkeerd"'
    ),
    (
        "    - text: E-mailadres van de provider vertrouwen, ook als het niet als geverifieerd "
        "is gemarkeerd"
    ),
    (
        '    - paragraph: "Een bestaand account koppelt nooit vanzelf: de gebruiker logt in met '
        "zijn wachtwoord en koppelt bij Account. Daarna telt alleen het account bij de provider "
        "zelf. Inloggen met wachtwoord en #FA blijft altijd werken. Nieuwe accounts (alleen als er "
        'nog geen account met dat adres is) zijn gewone gebruikers."'
    ),
    '    - button "Opslaan"',
]
ERIN: dict[str, tuple[str, list[str]]] = {
    "eva /account": ('- region "Meldingen"', OVER),
    "gijs /account": ('- region "Meldingen"', OVER),
    "jonas /account": ('- region "Meldingen"', OVER),
    "jonas /beheer/beveiliging": ("  - 'region \"HTTPS: Uit: alleen http\"':", OIDC_ERIN),
}
# Fase 7 (Nextcloud-apps, docs/fase-7/nextcloud-en-truenas.md): /account toont voor wie geen gast is
# "Apps en synchronisatie", vóór "Over dit platform" (web/src/Account.tsx, AppPasswords).


def apps(email: str) -> list[str]:
    return [
        '  - region "Apps en synchronisatie":',
        '    - heading "Apps en synchronisatie" [level=#]',
        "    - paragraph: Koppel de Nextcloud-app (Windows, Mac, Linux, Android, iOS) met je "
        "serveradres; de app opent zelf een inlogpagina. Voor rclone, TrueNAS of een andere "
        "WebDAV-client maak je hier een app-wachtwoord.",
        "    - paragraph:",
        '      - text: "Serveradres voor de Nextcloud-app:"',
        "      - code: http://#.#.#.#:#",
        '      - text: "WebDAV-adres:"',
        f"      - code: http://#.#.#.#:#/remote.php/dav/files/{email}/",
        "    - paragraph: Nog geen gekoppelde apps.",
        "    - text: Naam (bijv. TrueNAS of rclone)",
        '    - textbox "Naam (bijv. TrueNAS of rclone)"',
        '    - button "App-wachtwoord maken" [disabled]',
    ]


APPS_ERIN = {"eva /account": apps("eva@voorbeeld.nl"), "jonas /account": apps("jonas@voorbeeld.nl")}


# Wat de web van 0.8.2 erbij toont: de link Dubbel (/dubbel) in het hoofdmenu, direct na
# Prullenbak, voor wie eigen bestanden heeft (niet voor de gast, en zonder login is er geen menu;
# web/src/App.tsx). Met of zonder de analyse: /dubbel was er al in 0.8.0, alleen via /fotos. Op
# elke pagina met het hoofdmenu precies één keer; de viewer van Eva is alleen het dialoog.
PRULLENBAK = ['    - link "Prullenbak":', "      - /url: /prullenbak"]
DUBBEL = ['    - link "Dubbel":', "      - /url: /dubbel"]
# Sport (de Strava-vervanger): de link Sport direct voor "Gedeeld met mij" (na Muziek als media
# aan staat), voor dezelfde mensen als Dubbel
GEDEELD = '    - link "Gedeeld met mij":'
SPORT = ['    - link "Sport":', "      - /url: /sport"]
# Tools (/tools): de link Tools direct voor "Gedeeld met mij" (na Sport), voor iedereen die is
# ingelogd, ook de gast; dus op elke pagina met het hoofdmenu
HOOFDMENU = '  - navigation "Hoofdmenu":'
TOOLS = ['    - link "Tools":', "      - /url: /tools"]
# Studio (/studio, alle editors): direct na Tools, voor dezelfde mensen als Dubbel (niet de gast)
CRAFTS = ['    - link "Studio":', "      - /url: /studio"]
# Apps (/apps): de link Apps als laatste van het hoofdmenu, na Dubbel en (voor een beheerder)
# Beheer, voor dezelfde mensen als Dubbel (web/src/App.tsx)
BEHEER_LINK = ['    - link "Beheer":', "      - /url: /beheer"]
APPS_LINK = ['    - link "Apps":', "      - /url: /apps"]
# Plugins (docs/plugins.md): het laatste tabblad van Beheer, altijd (web/src/Beheer.tsx)
BEHEER_TABS = '  - navigation "Onderdelen van beheer":'
PLUGINS_TAB = ['    - link "Plugins":', "      - /url: /beheer/plugins"]


def met_plugins(boom: list[str]) -> list[str]:
    if BEHEER_TABS not in boom:
        return boom
    j = boom.index(BEHEER_TABS) + 1
    while j < len(boom) and boom[j].startswith("    "):
        j += 1
    return boom[:j] + PLUGINS_TAB + boom[j:]


MENU_082 = {f"{wie} {pad}" for wie in ("eva", "jonas") for pad in (*PAGINAS, VIEWER)}
MENU_082.discard(f"eva {VIEWER}")

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{32}")
_GELEDEN = re.compile(
    r"\b(\d+|een|één)\s+(seconde|seconden|minuut|minuten|uur|uren|dag|dagen)\s+geleden\b"
)
_MAAND = re.compile(
    r"\b(januari|februari|maart|april|mei|juni|juli|augustus|september|oktober|november|"
    r"december|jan|feb|mrt|apr|jun|jul|aug|sep|sept|okt|nov|dec)\b\.?",
    re.I,
)
_DAG = re.compile(r"\b(maandag|dinsdag|woensdag|donderdag|vrijdag|zaterdag|zondag)\b", re.I)
_GETAL = re.compile(r"\d+")
# Een grootte in KB of MB (de database groeit met elke migratie over 1 MB heen; 0023 deed dat)
_KB_MB = re.compile(r"(#(?:,#)?) (?:KB|MB)\b")


def eenheid(regel: str) -> str:
    """KB en MB gelijk, voor de opname van 0.8.0 en voor nu."""
    return _KB_MB.sub(r"\1 <KB|MB>", regel)


def gelijk(tekst: str) -> str:
    """Wat per run verschilt gelijk: ids, "… geleden", maanden, dagen en getallen."""
    tekst = _ID.sub("<id>", tekst)
    tekst = _GELEDEN.sub("<geleden>", tekst)
    tekst = _MAAND.sub("<maand>", tekst)
    tekst = _DAG.sub("<dag>", tekst)
    return eenheid(_GETAL.sub("#", tekst))


def jpeg() -> bytes:
    """Een kleine, vaste JPEG (zoals api/tests/uit080/wandel.py)."""
    from PIL import Image

    img = Image.new("RGB", (64, 48))
    img.putdata([((x * 4) % 256, (y * 5) % 256, 128) for y in range(48) for x in range(64)])
    out = io.BytesIO()
    img.save(out, "JPEG", quality=80)
    return out.getvalue()


PDF = (
    b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
    b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n"
    b"trailer<</Root 1 0 R>>\n%%EOF\n"
)


@dataclass
class Wereld:
    server: Server
    wie: dict[str, Account]
    waarden: dict[str, str]


@pytest.fixture(scope="module")
def wereld(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Wereld]:
    """Een eigen app met de analyse uit (zoals 0.8.0) en vaste namen en adressen."""
    base = Path(tmp_path_factory.mktemp("uit080"))
    server = Server(base / "data", web_dist=WEB_DIST)
    try:
        server.start()
        jonas = make_admin(server, email="jonas@voorbeeld.nl", name="Jonas")
        eva = create_user(server, jonas, name="Eva", email="eva@voorbeeld.nl")
        gijs = create_user(server, jonas, "guest", name="Gijs", email="gijs@voorbeeld.nl")
        foto = upload(server, eva, "strand.jpg", jpeg())
        upload(server, eva, "verslag.pdf", PDF)
        vakantie = server.call(
            eva, "POST", f"{API}/files/{eva.root_id}/folders", json={"name": "Vakantie"},
            expect=201,
        ).json()  # fmt: skip
        album = server.call(eva, "POST", f"{API}/albums", json={"name": "Zomer"}, expect=201).json()
        server.call(
            eva, "POST", f"{API}/albums/{album['id']}/items", json={"node_ids": [foto]},
            expect=200,
        )  # fmt: skip
        server.call(eva, "POST", f"{API}/files/{foto}/people", json={"name": "Anna"}, expect=201)
        anna = server.call(eva, "GET", f"{API}/people", expect=200).json()["people"][0]["id"]
        wacht_op_previews(server, eva, [foto])
        wacht_op_rust(server, jonas)
        yield Wereld(
            server,
            {"eva": eva, "gijs": gijs, "jonas": jonas},
            {"map": vakantie["id"], "album": album["id"], "persoon": anna},
        )
    finally:
        server.stop()


@pytest.fixture
def browsers(
    browser: Any,
    wereld: Wereld,
    request: pytest.FixtureRequest,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Browsers]:
    """Contexts op de app van de wandeling; elke melding van de bewaking laat de test falen."""
    b = Browsers(browser, wereld.server)
    yield b
    problems = _browsers_teardown(request, b, artifacts_dir(tmp_path_factory))
    if problems:
        pytest.fail("Problemen in de browser:\n" + "\n".join(problems), pytrace=False)


def upload(server: Server, account: Account, naam: str, data: bytes) -> str:
    r = server.call(
        account,
        "PUT",
        f"{API}/files/{account.root_id}/upload",
        params={"name": naam},
        content=data,
        expect=201,
    )
    return r.json()["id"]


def wacht_op_previews(server: Server, account: Account, ids: list[str]) -> None:
    eind = time.monotonic() + 120
    stand: dict[str, Any] = {}
    while time.monotonic() < eind:
        stand = server.call(
            account, "POST", f"{API}/previews", json={"node_ids": ids}, expect=200
        ).json()
        if all(stand.get(i, {}).get("state") == "ready" for i in ids):
            return
        time.sleep(0.25)
    raise AssertionError(f"de previews kwamen niet binnen 120 s: {stand}")


def wacht_op_rust(server: Server, jonas: Account) -> None:
    """Tot er 2 s geen job loopt en niets verandert (/beheer/taken toont dan elke keer hetzelfde;
    analysis.ocr blijft klaarstaan, zonder media is er niemand die hem draait, zoals in 0.8.0)."""
    eind = time.monotonic() + 120
    vorige: Any = None
    sinds = time.monotonic()
    while time.monotonic() < eind:
        stand = server.call(jonas, "GET", f"{API}/admin/jobs", expect=200).json()
        if stand["running"] or stand["by_type"] != vorige:
            vorige, sinds = stand["by_type"], time.monotonic()
        elif time.monotonic() - sinds >= 2:
            return
        time.sleep(0.25)
    raise AssertionError(f"de jobs werden niet stil binnen 120 s: {vorige}")


class Verkeer:
    """De routes van de API die een pagina vraagt (zonder de stroom /api/v1/events, die altijd
    openstaat), en wanneer het stil is."""

    def __init__(self, page: Page, base: str) -> None:
        self.page = page
        self.base = base
        self.open: set[Any] = set()
        self.routes: set[str] = set()
        self.antwoorden: dict[str, set[int]] = {}
        self.laatst = time.monotonic()
        page.on("request", self._begin)
        page.on("response", self._antwoord)
        page.on("requestfinished", self._eind)
        page.on("requestfailed", self._eind)

    def _route(self, r: Any) -> str | None:
        pad, _, query = r.url.removeprefix(self.base).partition("?")
        if pad == f"{API}/events" or not pad.startswith(f"{API}/"):
            return None
        keys = sorted({p.split("=", 1)[0] for p in query.split("&") if p})
        return gelijk(f"{r.method} {pad}" + (f"?{'&'.join(keys)}" if keys else ""))

    def _begin(self, r: Any) -> None:
        if r.url.removeprefix(self.base).partition("?")[0] == f"{API}/events":
            return
        route = self._route(r)
        if route is not None:
            self.routes.add(route)
        self.open.add(r)
        self.laatst = time.monotonic()

    def _antwoord(self, r: Any) -> None:
        route = self._route(r.request)
        if route in ANTWOORD:
            self.antwoorden.setdefault(route, set()).add(r.status)

    def _eind(self, r: Any) -> None:
        self.open.discard(r)
        self.laatst = time.monotonic()

    def stil(self, rust: float = 1.0, seconden: float = 20.0) -> None:
        eind = time.monotonic() + seconden
        while time.monotonic() < eind:
            self.page.wait_for_timeout(100)
            if not self.open and time.monotonic() - self.laatst >= rust:
                return
        raise AssertionError(f"de pagina werd niet stil: {sorted(r.url for r in self.open)}")

    def neem(self) -> list[str]:
        routes, self.routes = sorted(self.routes), set()
        return routes


def boom(waar: Locator) -> list[str]:
    return gelijk(waar.aria_snapshot()).splitlines()


def loop(
    wereld: Wereld, browsers: Browsers, wie: str, antwoorden: dict[str, set[int]]
) -> dict[str, Any]:
    if wie == "niemand":
        context = browsers.new_context()
    else:
        context = browsers.context_as(wereld.wie[wie])
    page = context.new_page()
    verkeer = Verkeer(page, wereld.server.url)
    uit: dict[str, Any] = {}
    for sjabloon in PAGINAS:
        page.goto(sjabloon.format(**wereld.waarden))
        verkeer.stil()
        uit[f"{wie} {sjabloon}"] = {
            "titel": gelijk(page.title()),
            "pad": gelijk(page.evaluate("location.pathname + location.search")),
            "boom": boom(page.locator("body")),
            "api": verkeer.neem(),
        }
    if wie in ("eva", "jonas"):
        uit[f"{wie} {VIEWER}"] = viewer(page, verkeer)
    context.close()
    for route, statussen in verkeer.antwoorden.items():
        antwoorden.setdefault(route, set()).update(statussen)
    return uit


def viewer(page: Page, verkeer: Verkeer) -> dict[str, Any]:
    """Op /fotos de eerste foto (Tab tot de cel, Enter) en dan het infopaneel (i)."""
    page.goto("/fotos")
    verkeer.stil()
    cel = page.locator('[role=gridcell][tabindex="0"]')
    if cel.count() == 0:  # Jonas heeft geen foto's: de lege pagina is de uitkomst
        verkeer.neem()
        return {"boom": boom(page.locator("body")), "api": []}
    for _ in range(80):
        page.keyboard.press("Tab")
        if cel.evaluate("(e) => e === document.activeElement"):
            break
    verkeer.neem()
    page.keyboard.press("Enter")
    dialoog = page.get_by_role("dialog", name="strand.jpg", exact=True)
    dialoog.wait_for()
    page.keyboard.press("i")
    verkeer.stil()
    return {"boom": boom(dialoog), "api": verkeer.neem()}


# Onder het inlogformulier staat sinds reset-account (app.cli) de knop "Wachtwoord vergeten of
# kan niet inloggen?" in plaats van de zin van 0.8.0; op elke inlogpagina hetzelfde.
VERGETEN_080 = "  - paragraph: Wachtwoord vergeten? Vraag je beheerder om een nieuw wachtwoord."
KAN_NIET = ["  - paragraph:", '    - button "Wachtwoord vergeten of kan niet inloggen?"']


# Ontdekken (idee J4): op /fotos de link naar /fotos/ontdekken, direct voor de link Kaart
# (web/src/photos/PhotosPage.tsx)
KAART = re.compile(r'^(\s*)- link "Kaart":$')


def met_ontdekken(boom: list[str]) -> list[str]:
    for i in range(len(boom) - 2, -1, -1):
        m = KAART.match(boom[i])
        if m and boom[i + 1].strip() == "- /url: /fotos/kaart":
            pre = m.group(1)
            boom = (
                boom[:i]
                + [f'{pre}- link "Ontdekken":', f"{pre}  - /url: /fotos/ontdekken"]
                + boom[i:]
            )
    return boom


# Het beveiligingslog (BACKLOG punt 2) op /beheer/beveiliging: de rijen zijn de logins van deze
# run zelf (tijd, volgorde, apparaat), dus niet vast op te nemen. Het blok en zijn route tellen
# hier niet mee; api/tests/test_securitylog.py en web/src/admin/securityLog.test.ts testen ze.
LOGBLOK = '  - region "Beveiligingslog":'
LOGROUTE = "GET /api/v#/admin/security/events"


# Zo ook de openbare links (BACKLOG punt 22): de rijen hangen af van wat de wandeling deelt en
# wanneer (api/tests/test_admin_links.py en web/src/admin/links.test.ts testen ze)
LINKBLOK = '  - region "Openbare links":'
LINKROUTE = "GET /api/v#/admin/links"
# En de agenda-abonnementen voor de beheerder (BACKLOG punt 40; api/tests/
# test_agenda_abonnementen.py en web/src/admin/subscriptions.test.ts)
ABOBLOK = '  - region "Agenda-abonnementen":'
ABOROUTE = "GET /api/v#/admin/agenda/subscriptions"
# Wie het achtergrondwerk deed (punt 55), op het overzicht van /beheer
ACHTERBLOK = '    - region "Rondes op één node":'
ACHTERROUTE = "GET /api/v#/admin/background"
# NAS-sync (#195, #198) onderaan /beheer/media: de stand hangt af van PLATFORM_NAS_DIR van de
# server, niet van de web (api/tests/test_nassync.py en web/src/admin/nas.test.ts testen het)
NASBLOK = '  - region "NAS-sync":'
NASROUTE = "GET /api/v#/admin/nas"
# Huisstijl (logo, achtergrond en accentkleur) op het overzicht van /beheer: e2e/test_admin.py
# test_huisstijl_logo_en_achtergrond test het blok
HUISSTIJLBLOK = '    - region "Huisstijl":'
# Bugfixronde 8/12 (#377): op /beheer/opslag het blok "Bestanden per bibliotheek" met zijn eigen
# route (api/tests/test_libstorage.py en e2e/test_bibliotheken_opslag.py testen het)
BIBLIOTHEKENBLOK = '    - region "Bestanden per bibliotheek":'
BIBLIOTHEKENROUTE = "GET /api/v#/admin/storage/libraries"
# 8/12 (#386): Mijn bestanden toont elke bibliotheek als eigen sectie; de schil vraagt welke er
# zijn (snel, zonder tellen), los van de lijst (e2e/test_bibliotheken_opslag.py test de secties)
SECTIESROUTE = "GET /api/v#/blobinfo/sections"


def zonder_log(boom: list[str]) -> list[str]:
    blokken = (LOGBLOK, LINKBLOK, ABOBLOK, ACHTERBLOK, NASBLOK, HUISSTIJLBLOK, BIBLIOTHEKENBLOK)
    for blok in blokken:
        if blok not in boom:
            continue
        i = boom.index(blok)
        insprong = len(blok) - len(blok.lstrip())
        j = i + 1
        while j < len(boom) and len(boom[j]) - len(boom[j].lstrip()) > insprong:
            j += 1
        boom = boom[:i] + boom[j:]
    return boom


# Meldingen (BACKLOG punt 7): het belletje staat in de balk tussen het zoekveld en het
# accountmenu, voor iedereen die is ingelogd (web/src/notify/Bell.tsx)
ZOEKVELD = '    - combobox "Zoeken"'
BELLETJE = '  - button "Meldingen, # ongelezen"'
# Wat het belletje vraagt: bij het laden en bij elke live melding, dus niet op een vaste plek in
# de wandeling. Die route telt hier niet mee (api/tests/test_notify.py test hem).
MELDINGEN = "GET /api/v#/notifications"
# Plugins (docs/plugins.md): de schil vraagt één keer welke plugins aan staan, en een link van een
# plugin in het hoofdmenu (Inzichten) komt pas daarna, dus niet op een vaste plek in de wandeling
PLUGINROUTE = "GET /api/v#/plugins"
# De downloadbalk van Torrents (media/TorrentBar.tsx) vraagt voor een beheerder met media aan de
# lopende downloads, los van de pagina
TORRENTBAR = "GET /api/v#/arr/torrents/downloads"
INZICHTEN = ['    - link "Inzichten":', "      - /url: /inzichten"]
# Jonas 8-12 ("inzichten naar beheer"): Inzichten is een tabblad van Beheer zodra de plugins
# geladen zijn (web/src/Beheer.tsx), dus ook niet op een vaste plek in de wandeling
BEHEER_INZICHTEN = ['    - link "Inzichten":', "      - /url: /beheer/inzichten"]
# Tabbladbalk (testronde 8/12): de schil vraagt één keer je favorieten (api/app/routers/menu.py),
# en naast het zoekveld staat de knop van de launcher (web/src/nav/Launcher.tsx)
MENUROUTE = "GET /api/v#/menu"
LAUNCHER = '  - button "Alle apps"'
# Huisstijl (api/app/routers/branding.py): de schil en het inlogscherm vragen één keer het eigen
# logo, de achtergrond en de accentkleur, los van de pagina
HUISSTIJL = "GET /api/v#/branding"
# 7-12: het belscherm van Gesprekken (plugin gesprekken, web/src/gesprekken/CallHost.tsx) vraagt
# één keer of er al een oproep overgaat, los van de pagina (api/tests/test_gesprekken.py)
GESPREKKEN = "GET /api/v#/gesprekken/oproepen"


# 1-12 (Jonas): Agenda als tab in het hoofdmenu (na Vandaag, pas als de plugins geladen zijn,
# zoals Inzichten) en Dubbel als knop "Dubbele bestanden" bovenaan Bestanden in plaats van in het
# hoofdmenu. Beide uit de boom van nu; Dubbel komt niet meer in het menu (met_081)
AGENDA = ['    - link "Agenda":', "      - /url: /agenda"]
DUBBEL_KNOP = 'link "Dubbele bestanden":'


THEMA_UITLEG = "    - paragraph: Het thema geldt op dit apparaat; de taal ook bij je account."
START_VANDAAG = [
    '    - checkbox "Open Vandaag als eerste pagina na het inloggen (in deze browser)"',
    "    - text: Open Vandaag als eerste pagina na het inloggen (in deze browser)",
]


WELKOM_KNOPPEN = ('- button "Rondleiding"', '- button "Voorbeeldmappen maken"')


def zonder_nieuw(boom: list[str], key: str) -> list[str]:
    """Zonder de link Agenda in het menu, en op Bestanden (/) zonder de knop Dubbele bestanden
    (op /fotos stond die link al in 0.8.0)."""
    uit: list[str] = []
    i = 0
    while i < len(boom):
        if boom[i : i + 2] == AGENDA:
            i += 2
            continue
        knop = tuple(r.strip() for r in boom[i : i + 2]) in (
            (f"- {DUBBEL_KNOP}", "- /url: /dubbel"),
            ('- link "Prullenbak":', "- /url: /prullenbak"),
        )
        if key.endswith(" /") and knop:
            i += 2
            continue
        # Het voorbeeldpaneel in Bestanden (UX 1-12): de knop Voorbeeld in de werkbalk
        if boom[i].strip() == '- button "Voorbeeld"':
            i += 1
            continue
        # Het welkom in een lege eigen hoofdmap (UX 1-12, idee 6): tekst en twee knoppen
        r = boom[i].strip()
        if r.startswith("- paragraph: Nieuw hier?") or r in WELKOM_KNOPPEN:
            i += 1
            continue
        if r == "- paragraph:" and i + 1 < len(boom) and boom[i + 1].strip() in WELKOM_KNOPPEN:
            i += 1
            continue
        uit.append(boom[i])
        i += 1
    return uit


# 7-12 (Jonas): de tab "Mail & meldingen" (plugins mail en ntfy-client), na Foto's; komt zoals
# Inzichten pas als de plugins geladen zijn
BERICHTEN = ['    - link "Mail & meldingen":', "      - /url: /mail"]
# 7-12: de tab Games (plugin games), na Muziek als media aan staat
GAMES = ['    - link "Games":', "      - /url: /games"]
# 7-12: de tab Dashboard (plugin dashboard), vooraan in het menu
DASHBOARD = ['    - link "Dashboard":', "      - /url: /dashboard"]
UITLEG = '- button "Hoe werkt dit?"'


def zonder_inzichten(boom: list[str]) -> list[str]:
    uit: list[str] = []
    i = 0
    while i < len(boom):
        if boom[i : i + 2] in (INZICHTEN, BEHEER_INZICHTEN, BERICHTEN, GAMES, DASHBOARD):
            i += 2
            continue
        # 7-12: de knop "Hoe werkt dit?" in elke paginakop (plugin uitleg); 8-12: de launcher
        if boom[i].strip() == UITLEG or boom[i] == LAUNCHER:
            i += 1
            continue
        uit.append(boom[i])
        i += 1
    return uit


# 7-12 (Jonas 6-12): het hoofdmenu per categorie (web/src/ui/NavGroup.tsx): knoppen met een
# uitklaplijst in plaats van losse links. Wat erin staat, testen de unit-tests (router.test.ts);
# hier valt de inhoud van het hoofdmenu weg, zowel in de opname als nu
def zonder_menu(boom: list[str]) -> list[str]:
    uit: list[str] = []
    i = 0
    while i < len(boom):
        uit.append(boom[i])
        if boom[i].strip() == HOOFDMENU.strip():
            diep = len(boom[i]) - len(boom[i].lstrip())
            i += 1
            while i < len(boom) and len(boom[i]) - len(boom[i].lstrip()) > diep:
                i += 1
            continue
        i += 1
    return uit


def met_belletje(boom: list[str]) -> list[str]:
    for i in range(len(boom) - 1, -1, -1):
        if boom[i] == ZOEKVELD and i + 1 < len(boom) and boom[i + 1].startswith('  - button "'):
            boom = boom[: i + 1] + [BELLETJE] + boom[i + 1 :]
    return boom


# Passkeys (BACKLOG punt 8): onder "Inloggen" de knop "Inloggen met een passkey" en op /account
# het blok Passkeys. Beide laden lazy na de pagina, dus soms wel en soms niet in de boom; ze tellen
# hier niet mee (api/tests/test_passkeys.py en web/src/passkeys/webauthn.test.ts testen ze).
PASSKEY_OF = "  - text: of"
PASSKEY_KNOP = '  - button "Inloggen met een passkey"'
PASSKEYBLOK = '  - region "Passkeys":'
PASSKEYROUTE = "GET /api/v#/auth/passkeys"


# Plugin ntfy (6-12, docs/ntfy.md): het blok "Meldingen op je telefoon" op /account en de vraag
# naar je onderwerp. Nieuw na 0.8.0; komt pas als de plugins geladen zijn.
NTFYBLOK = '  - region "Meldingen op je telefoon":'
NTFYROUTE = "GET /api/v#/ntfy"


def zonder_ntfy(boom: list[str]) -> list[str]:
    if NTFYBLOK not in boom:
        return boom
    i = boom.index(NTFYBLOK)
    j = i + 1
    while j < len(boom) and boom[j].startswith("    "):
        j += 1
    return boom[:i] + boom[j:]


def zonder_passkeys(boom: list[str]) -> list[str]:
    uit: list[str] = []
    i = 0
    while i < len(boom):
        if boom[i] == PASSKEY_OF and uit and uit[-1] == '  - button "Inloggen"':
            i += 2 if i + 1 < len(boom) and boom[i + 1] == PASSKEY_KNOP else 1
            continue
        if boom[i] == PASSKEYBLOK:
            i += 1
            while i < len(boom) and boom[i].startswith("    "):
                i += 1
            continue
        uit.append(boom[i])
        i += 1
    return uit


# Recent (BACKLOG punt 13): op de hoofdmap van Bestanden een knop naar /recent, direct na de kop
# (web/src/Files.tsx); niet in een submap
KOP_BESTANDEN = '  - heading "Bestanden" [level=#]'
# Favorieten (BACKLOG punt 25): daarnaast een knop naar /favorieten. De lijst met sterren laadt
# na de pagina (voor het menu), dus die route telt hier niet mee (api/tests/test_favorites.py)
RECENT = [
    '  - link "Recent":',
    "    - /url: /recent",
    '  - link "Favorieten":',
    "    - /url: /favorieten",
    '  - link "Activiteit":',
    "    - /url: /activiteit",
]
FAVROUTE = "GET /api/v#/favorites/ids"


def met_recent(key: str, boom: list[str]) -> list[str]:
    if "/map/" in key:
        return met_activiteit(boom)
    if not key.endswith(" /") or KOP_BESTANDEN not in boom:
        return boom
    i = boom.index(KOP_BESTANDEN) + 1
    return boom[:i] + RECENT + boom[i:]


# Activiteit (BACKLOG punt 32): in een geladen submap een knop naar /activiteit?map=<id>, direct
# na de kop (niet als de map niet (meer) bestaat)
ACTIVITEIT = ['  - link "Activiteit":', "    - /url: /activiteit?map=<id>"]


def met_activiteit(boom: list[str]) -> list[str]:
    pad = '  - navigation "Pad"'
    for i, regel in enumerate(boom[:-1]):
        if regel.startswith(pad) and i + 1 < len(boom):
            # De kop komt na het pad (en de links erin)
            for j in range(i + 1, len(boom)):
                if boom[j].startswith("  - heading "):
                    if j + 1 < len(boom) and boom[j + 1].startswith("  - alert"):
                        return boom
                    return boom[: j + 1] + ACTIVITEIT + boom[j + 1 :]
            return boom
    return boom


# Vandaag (BACKLOG punt 46): in het hoofdmenu een link naar /vandaag, vóór Bestanden (niet voor
# een gast: die heeft ook geen Bestanden)
HOOFDMENU = '  - navigation "Hoofdmenu":'
VANDAAG = ['    - link "Vandaag":', "      - /url: /vandaag"]


def met_vandaag(boom: list[str]) -> list[str]:
    for i in range(len(boom) - 1):
        if boom[i] == HOOFDMENU and boom[i + 1] == '    - link "Bestanden":':
            return boom[: i + 1] + VANDAAG + boom[i + 1 :]
    return boom


# 7-12: Gedeeld met mij is een tabblad van Bestanden (web/src/shares/SharedTabs.tsx): de
# tabbladen heten nu "Bestanden", met Mijn bestanden ervoor, en staan ook bovenaan Mijn bestanden
BESTANDEN_TABS = [
    '  - navigation "Bestanden":',
    '    - link "Mijn bestanden":',
    "      - /url: /",
    '    - link "Gedeeld met mij":',
    "      - /url: /gedeeld",
    '    - link "Gedeeld door mij":',
    "      - /url: /gedeeld/door-mij",
    # 7-12: Externe opslag (plugin extern, standaard aan) als vierde tabblad
    '    - link "Externe opslag":',
    "      - /url: /extern",
]
EXTERN_TAB = BESTANDEN_TABS[-2:]
MAP_ACTIES = '  - toolbar "Acties voor deze map":'


def met_tabs(key: str, boom: list[str]) -> list[str]:
    if '  - navigation "Gedeeld":' in boom:
        i = boom.index('  - navigation "Gedeeld":')
        boom = boom[:i] + BESTANDEN_TABS[:3] + boom[i + 1 :]
        if "      - /url: /gedeeld/door-mij" in boom[i:]:
            j = boom.index("      - /url: /gedeeld/door-mij", i) + 1
            boom = boom[:j] + EXTERN_TAB + boom[j:]
    if key.endswith(" /") and MAP_ACTIES in boom:
        i = boom.index(MAP_ACTIES)
        boom = boom[:i] + BESTANDEN_TABS + boom[i:]
    return boom


def met_081(key: str, boom: list[str]) -> list[str]:
    """De boom van 0.8.0 met precies wat 0.8.1 anders toont (ANDERS) en erbij toont (ERIN), en
    wat 0.8.2 erbij toont (MENU_082: Dubbel, en later Sport), en Tools in elk hoofdmenu."""
    if VERGETEN_080 in boom:
        i = boom.index(VERGETEN_080)
        boom = boom[:i] + KAN_NIET + boom[i + 1 :]
    for regel, nieuw in ANDERS.get(key, []):
        assert boom.count(regel) == 1, (key, regel)
        boom = [nieuw if r == regel else r for r in boom]
    if key in ERIN:
        voor, regels = ERIN[key]
        assert boom.count(voor) == 1, (key, voor)
        i = boom.index(voor)
        boom = boom[:i] + regels + boom[i:]
    plekken = [i for i in range(len(boom) - 1) if boom[i : i + 2] == PRULLENBAK]
    assert len(plekken) == (1 if key in MENU_082 else 0), (key, plekken)
    if key in MENU_082:
        # Dubbel stond hier tot 1-12, en Prullenbak zelf ook: nu knoppen in Bestanden
        # (zonder_nieuw hieronder)
        assert GEDEELD in boom[max(0, plekken[0] - 40) : plekken[0]], (key, GEDEELD)
        j = plekken[0]
        boom = boom[:j] + boom[j + 2 :]
        if boom[j : j + 2] == BEHEER_LINK:
            j += 2
        boom = boom[:j] + APPS_LINK + boom[j:]
        # Het eerste "Gedeeld met mij" is dat van het menu (op /gedeeld staat er nog een in de tabs)
        i = boom.index(GEDEELD)
        boom = boom[:i] + SPORT + boom[i:]
    if HOOFDMENU in boom:
        i = boom.index(GEDEELD, boom.index(HOOFDMENU))
        boom = boom[:i] + TOOLS + (CRAFTS if key in MENU_082 else []) + boom[i:]
    # 1-12: "Vandaag als eerste pagina" staat bij Account → Taal en weergave (was op Vandaag)
    if key in MENU_082 and key.endswith(" /account"):
        i = boom.index(THEMA_UITLEG) + 1
        boom = boom[:i] + START_VANDAAG + boom[i:]
    if key in APPS_ERIN:
        i = boom.index(OVER[0])
        boom = boom[:i] + APPS_ERIN[key] + boom[i:]
    return met_tabs(
        key, met_plugins(met_vandaag(met_recent(key, met_belletje(met_ontdekken(boom)))))
    )


def verschil(oud: dict[str, Any], nu: dict[str, Any]) -> str:
    regels: list[str] = []
    for key in sorted(set(oud) | set(nu)):
        if oud.get(key) == nu.get(key):
            continue
        a = json.dumps(oud.get(key), indent=1, ensure_ascii=False).splitlines()
        b = json.dumps(nu.get(key), indent=1, ensure_ascii=False).splitlines()
        regels += [f"== {key}"] + list(difflib.unified_diff(a, b, "0.8.0", "nu", lineterm=""))
    return "\n".join(regels[:400])


def test_met_de_analyse_uit_elke_pagina_zoals_in_080(wereld: Wereld, browsers: Browsers) -> None:
    nu: dict[str, Any] = {}
    antwoorden: dict[str, set[int]] = {}
    for wie in WIE:
        nu.update(loop(wereld, browsers, wie, antwoorden))
    if OPNEMEN:
        assert os.environ.get("E2E_WEB_DIST"), "opnemen alleen met de web van 0.8.0"
        OPNAME.write_text(
            json.dumps({"bron": "3fca440", "paginas": nu}, indent=1, ensure_ascii=False) + "\n"
        )
    oud = json.loads(OPNAME.read_text())["paginas"]
    assert len(oud) == len(PAGINAS) * len(WIE) + 2
    assert set(nu) == set(oud)
    # Opgenomen met de web van 0.8.0 is er niets erbij; met die van nu precies ERBIJ, ANDERS en ERIN
    erbij = {} if OPNEMEN else ERBIJ
    verwacht = {
        key: {**pagina, "api": sorted(set(pagina["api"]) | set(erbij.get(key, [])))}
        for key, pagina in oud.items()
    }
    if not OPNEMEN:
        assert set(ANDERS) | set(ERIN) <= set(oud)
        for key, pagina in verwacht.items():
            pagina["boom"] = zonder_menu(met_081(key, [eenheid(r) for r in pagina["boom"]]))
    assert not any(set(erbij[key]) & set(oud[key]["api"]) for key in erbij)
    for key, pagina in nu.items():
        boom = zonder_ntfy(zonder_inzichten(zonder_passkeys(zonder_log(pagina["boom"]))))
        pagina["boom"] = zonder_menu(zonder_nieuw(boom, key))
        pagina["api"] = [
            r
            for r in pagina["api"]
            if r
            not in (
                LOGROUTE,
                LINKROUTE,
                ABOROUTE,
                ACHTERROUTE,
                NASROUTE,
                MELDINGEN,
                PLUGINROUTE,
                TORRENTBAR,
                PASSKEYROUTE,
                NTFYROUTE,
                FAVROUTE,
                HUISSTIJL,
                GESPREKKEN,
                MENUROUTE,
                BIBLIOTHEKENROUTE,
                SECTIESROUTE,
            )
        ]
    assert nu == verwacht, "anders dan de web van 0.8.0:\n" + verschil(verwacht, nu)
    # De routes erbij antwoorden zoals in 0.8.0: 501 not_built("X3") en de instellingen
    assert {r: s for r, s in antwoorden.items() if r in set().union(*erbij.values())} == {
        r: ANTWOORD[r] for r in set().union(*erbij.values())
    }


def test_over_met_de_analyse_uit_voor_de_gast(wereld: Wereld, browsers: Browsers) -> None:
    """/over (I2; Keuze 29 en K1-13) met de analyse uit, voor de gast Gijs: de bronnen van de kaart
    (de plaatsen van GeoNames met CC BY 4.0) en de modellen en pakketten van de analyse, elk met
    hun licentie. De pagina vraagt de API niets buiten wat de schil op elke pagina vraagt: precies
    de routes van "gijs /bestaat-niet" in de opname van 0.8.0."""
    page = browsers.context_as(wereld.wie["gijs"]).new_page()
    verkeer = Verkeer(page, wereld.server.url)
    page.goto("/over")
    verkeer.stil()
    main = page.get_by_role("main")
    expect(page).to_have_title("Over dit platform · Platform")
    expect(main.get_by_role("heading", name="Over dit platform", level=1)).to_be_visible()
    for regel in (
        "Plaatsnamen: GeoNames cities1000 (als rg_cities1000.csv uit reverse_geocoder 1.5.1), "
        "CC BY 4.0.",
        "Landen: Natural Earth 1:10m admin-0 v5.1.2 (publiek domein).",
        "Gezichten vinden: YuNet 2026may van opencv_zoo, MIT, Copyright (c) 2020 Shiqi Yu.",
        "Gezichten herkennen: SFace 2021dec van opencv_zoo, Apache-2.0.",
        "Zoeken op beeld: SigLIP 2 B/32-256 van Google (google/siglip2-base-patch32-256), "
        "Apache-2.0.",
        "onnxruntime 1.31.1: MIT",
    ):
        expect(main.get_by_role("listitem").filter(has_text=regel)).to_have_text(regel)
    oud = json.loads(OPNAME.read_text())["paginas"]
    # Zonder wat het belletje vraagt (Meldingen, BACKLOG punt 7) en de lijst van plugins
    los = (MELDINGEN, PLUGINROUTE, HUISSTIJL, MENUROUTE)
    assert [r for r in verkeer.neem() if r not in los] == oud["gijs /bestaat-niet"]["api"]
