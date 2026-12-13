"""Personen (fase 6, Z6; Keuze 37, 38, 41, 43, 44) in de browser, alleen met het toetsenbord:
Tab, Enter, Spatie, de pijlen en typen; nergens een klik (docs/fase-6/toetsenbord-z6.md).

- Een persoon toevoegen met een kader: de viewer (Enter), het infopaneel (I), "Persoon
  toevoegen", een nieuwe naam typen en met Enter kiezen, "Kader tekenen" (Spatie), het kader met
  de pijlen verplaatsen en met Shift groter maken, Toevoegen. Met het formulier open bladeren →
  en End niet door de viewer; zonder formulier wel, en dan staat de focus op het beeld.
- Zoeken op de naam: /fotos/personen, typen, Enter opent de persoon; ook de groep personen in
  GET /search. In de web van Z4 (sinds de samenvoeging van golf 2): Ctrl+K en de naam geven de
  persoon onder Personen in de suggesties; Enter zet het filter person op /zoeken, met de naam
  op de chip. Op /zoeken?q= staat de persoon in de groep bovenaan, en Enter zet hetzelfde filter
  (Keuze 38).
- Het filter op /fotos: de persoon kiezen (↓, Enter), alleen zijn foto; een soort zonder treffers
  (de lege staat), Filters wissen; een datum Vanaf typen geeft één vraag, bij Tab. Het filter
  blijft in de pagina, nooit in de adresbalk.
- "Vandaag, N jaar geleden" met een vaste dag: de test zet ?day= op het verzoek (nooit de klok
  van vandaag), opent een herinnering en verbergt de dag.
- De pagina van één persoon: de volgorde van Tab, F2 (hernoemen; de focus gaat terug naar het
  raster), Verbergen en "Verborgen personen tonen" op /fotos/personen, Niet in herinneringen,
  Samenvoegen (de combobox in het dialoog), het raster (pijlen, viewer, Spatie, Mod+A en
  Downloaden als zip) en Wissen (Shift+Delete en de knop, met de vraag). Hangt de vraag naar de
  stand van gezichten, dan komt het dialoog na 3 s toch, en een tweede Shift+Delete vraagt dan
  niets (0.8.2; de DOM-test van review integratie-2, C5).
- Account → Foto's: gezichten en zoeken op beeld aanzetten kan nog niet (de API zegt 409); de
  reden staat onder het vinkje, het vinkje blijft uit en de rest van de pagina werkt door.
- Land, Plaats en Camera op /fotos (I1, S7): met een places.sqlite uit de kleine bronnen van
  api/tests/geo (zoals test_zoek_kaart.py) komen Land en Plaats met de tijdlijn; een land maakt de
  lijst Plaatsen korter en haalt een plaats buiten dat land uit het filter, een camera telt pas bij
  Enter (één vraag), Filters wissen zet alles terug.

De foto's komen van een vaste dag (LATEST), niet van nu.
"""

from __future__ import annotations

import re
import time
import zipfile
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Locator, Page, expect
from tests.search import fixtures as F

import seed
from test_zoek_kaart import AMSTERDAM, met_plaatsen, upload, wacht_op_plek, zonder_plaatsen

pytestmark = pytest.mark.zoek

PHOTOS = 4
STEP = timedelta(days=40)
# Vast: de nieuwste foto is van 19 mei 2026 (LATEST min één stap), de oudste van 19 januari
LATEST = datetime(2026, 6, 28, 12, 0, tzinfo=UTC)
FOCUSED = '[role=gridcell][tabindex="0"]'
ACTIEF = """() => {
  const a = document.activeElement;
  if (!a) return "-";
  const naam = (a.getAttribute("aria-label") || a.textContent || "").trim();
  return `${a.tagName} ${naam.slice(0, 40)}`;
}"""


def tab_to(page: Page, target: Locator, limit: int = 40, back: bool = False) -> int:
    """Tab (of Shift+Tab) tot target de focus heeft; geeft het aantal keer."""
    target.wait_for(state="attached")
    gezien = []
    for i in range(limit):
        page.keyboard.press("Shift+Tab" if back else "Tab")
        if target.evaluate("(e) => e === document.activeElement"):
            return i + 1
        gezien.append(page.evaluate(ACTIEF))
    raise AssertionError(f"Tab kwam niet bij {target}: {gezien}")


def twee_frames(page: Page) -> None:
    """Wat een toets deed (een ander bestand in de viewer), staat er na twee frames."""
    page.evaluate(
        "() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))"
    )


# Elke layout shift sinds het laden (zonder invoer vlak ervoor), zoals CLS hem telt
SCHUIVEN = """
window.__schuiven = [];
new PerformanceObserver((l) => l.getEntries().forEach((e) => {
  if (!e.hadRecentInput) window.__schuiven.push(e.value);
})).observe({ type: "layout-shift", buffered: true });
"""
# Boven de tijdlijn komen de filters en de herinneringen in dezelfde commit als de tijdlijn; voor
# golf 2 was /fotos 0 (review golf 2, web F: daarna 0,06 en met herinneringen 0,17)
MAX_SCHUIVEN = 0.01


def schuiven(page: Page) -> float:
    """De som van de layout shifts van deze pagina tot nu."""
    twee_frames(page)
    page.wait_for_timeout(300)  # de observer meldt pas na het frame
    return page.evaluate("() => window.__schuiven.reduce((a, b) => a + b, 0)")


def is_zoeken(r) -> bool:
    return "/api/v1/search?" in r.url and r.request.method == "GET"


def is_suggestie(r) -> bool:
    return "/api/v1/search/suggest?" in r.url and r.request.method == "GET"


def patch_instellingen(r) -> bool:
    return r.request.method == "PATCH" and r.url.endswith("/api/v1/me/photo-settings")


def toast(page: Page, tekst: str) -> Locator:
    """Een melding (niet de kopie voor de schermlezer)."""
    return page.get_by_role("region", name="Meldingen").get_by_text(tekst, exact=True)


def cell(page: Page, i: int) -> Locator:
    return page.locator(f'[role=gridcell][data-index="{i}"]')


@pytest.fixture
def fien(user_factory, seeded):
    """Fien met vier foto's (foto-00000.webp is de nieuwste, 19 mei 2026)."""
    fien = user_factory(name="Fien Personen")

    def fill(data_dir):
        blobs = seed.make_blobs(data_dir, PHOTOS)
        seed.seed_folder(
            data_dir, fien, PHOTOS, blobs, name="Familie", photos_only=True, step=STEP,
            latest=LATEST,
        )  # fmt: skip

    seeded(fill)
    return fien


def test_persoon_toevoegen_met_kader_zoeken_en_filteren(server, fien, context_as):
    items = server.call(fien, "GET", "/api/v1/photos", expect=200).json()["items"]
    assert [i["name"] for i in items] == [f"foto-0000{i}.webp" for i in range(PHOTOS)]
    eerste = items[0]
    page = context_as(fien).new_page()
    page.add_init_script(SCHUIVEN)
    page.goto("/fotos")
    expect(cell(page, 0)).to_have_attribute("aria-label", re.compile(r"^foto-00000\.webp"))

    # --- de viewer en het infopaneel ---
    tab_to(page, page.locator(FOCUSED), limit=80)
    page.keyboard.press("Enter")
    viewer = page.get_by_role("dialog", name="foto-00000.webp", exact=True)
    expect(viewer).to_be_visible()
    page.keyboard.press("i")
    personen = viewer.get_by_role("region", name="Personen", exact=True)
    expect(personen.get_by_text("Nog niemand op deze foto.", exact=True)).to_be_visible()
    toevoegen = personen.get_by_role("button", name="Persoon toevoegen", exact=True)
    tab_to(page, toevoegen)
    page.keyboard.press("Enter")

    # --- een nieuwe naam typen en kiezen ---
    naam = personen.get_by_role("combobox", name="Naam", exact=True)
    expect(naam).to_be_focused()
    page.keyboard.type("Oma Ria", delay=20)
    nieuw = personen.get_by_role("option", name="Nieuwe persoon: Oma Ria", exact=True)
    expect(nieuw).to_be_visible()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(naam).to_have_value("Oma Ria")
    expect(personen.get_by_role("listbox")).to_be_hidden()

    # --- het kader: Spatie zet het aan, de pijlen verplaatsen, Shift maakt groter ---
    kader_aan = personen.get_by_label("Kader tekenen", exact=True)
    tab_to(page, kader_aan, limit=3)
    page.keyboard.press("Space")
    expect(kader_aan).to_be_checked()
    kader = personen.get_by_role("application", name="Kader op de foto", exact=True)
    tab_to(page, kader, limit=3)
    for _ in range(3):
        page.keyboard.press("ArrowRight")
    for _ in range(2):
        page.keyboard.press("Shift+ArrowDown")
    nu = "Kader 41 % van links, 25 % van boven, 30 % breed en 44 % hoog."
    expect(personen.get_by_text(nu, exact=True)).to_be_attached()
    # De pijlen bladerden niet door de viewer
    expect(viewer).to_be_visible()
    # Ook niet vanaf het vinkje of een knop van het formulier (review golf 2, web C): het
    # formulier blijft, met de focus waar hij stond
    tab_to(page, kader_aan, limit=3, back=True)
    for toets in ("ArrowRight", "End"):
        page.keyboard.press(toets)
        twee_frames(page)
        expect(kader_aan).to_be_focused()
    expect(viewer).to_be_visible()
    expect(naam).to_have_value("Oma Ria")

    # --- Toevoegen ---
    knop = personen.get_by_role("button", name="Toevoegen", exact=True)
    tab_to(page, knop, limit=5)
    page.keyboard.press("ArrowRight")
    twee_frames(page)
    expect(knop).to_be_focused()
    expect(viewer).to_be_visible()
    pad = f"/api/v1/files/{eerste['id']}/people"
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith(pad)
    ) as gepost:
        page.keyboard.press("Enter")
    antwoord = gepost.value
    assert antwoord.status == 201, antwoord.text()
    expect(toast(page, "Oma Ria staat nu op deze foto.")).to_be_visible()
    op_foto = personen.get_by_role("link", name="Oma Ria", exact=True)
    expect(op_foto).to_be_visible()
    expect(personen.get_by_text("met kader", exact=True)).to_be_visible()
    # De focus staat weer op Persoon toevoegen
    expect(toevoegen).to_be_focused()

    erop = server.call(fien, "GET", f"/api/v1/files/{eerste['id']}/people", expect=200).json()
    assert [(p["person"]["name"], p["source"]) for p in erop["people"]] == [("Oma Ria", "hand")]
    assert erop["people"][0]["box"] == pytest.approx([0.41, 0.25, 0.3, 0.44], abs=1e-6)
    oma = erop["people"][0]["person"]["id"]

    # Zonder formulier bladert → ook vanaf de link naar de persoon. Die link is bij de volgende
    # foto weg; de focus gaat dan naar het beeld, niet naar de body (review golf 2, web C)
    tab_to(page, op_foto, limit=5, back=True)
    page.keyboard.press("ArrowRight")
    volgende = page.get_by_role("dialog", name="foto-00001.webp", exact=True)
    expect(volgende).to_be_visible()
    expect(volgende.locator(".viewer-stage")).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(viewer).to_be_visible()
    expect(viewer.locator(".viewer-stage")).to_be_focused()
    page.keyboard.press("Escape")
    expect(viewer).to_be_hidden()

    # --- zoeken op de naam: de groep personen in /search en /fotos/personen ---
    gevonden = server.call(fien, "GET", "/api/v1/search", params={"q": "oma"}, expect=200).json()
    groep = gevonden["groups"]["people"]
    assert [(g["id"], g["name"], g["n"]) for g in groep] == [(oma, "Oma Ria", 1)]

    # --- het veld bovenaan (Z4): de persoon in de suggesties zet het filter person ---
    page.keyboard.press("Control+f")
    zoekveld = page.locator("#zoekveld")
    expect(zoekveld).to_be_focused()
    with page.expect_response(is_suggestie) as voorstel:
        page.keyboard.type("oma")
    assert [(p["id"], p["name"]) for p in voorstel.value.json()["people"]] == [(oma, "Oma Ria")]
    lijst = page.get_by_role("listbox", name="Suggesties")
    expect(lijst.get_by_role("group", name="Personen").get_by_role("option")).to_have_text(
        ["Oma Ria"]
    )
    expect(lijst.get_by_role("option")).to_have_text(
        ["Oma Ria", "Zoek 'oma' op wat er op je foto's staat"]
    )
    page.keyboard.press("ArrowDown")
    with page.expect_response(is_zoeken) as treffers:
        page.keyboard.press("Enter")
    namen = [h["node"]["name"] for h in treffers.value.json()["results"]]
    assert parse_qs(urlsplit(treffers.value.url).query)["person"] == [oma]
    assert namen == ["foto-00000.webp"]
    expect(page).to_have_url(re.compile(f"/zoeken\\?person={oma}$"))
    rijen = page.locator("#inhoud [role=grid] [role=row][aria-rowindex][data-index]")
    expect(rijen).to_have_count(1)
    expect(page.get_by_role("button", name="Filter weghalen: Oma Ria", exact=True)).to_be_visible()

    # --- /zoeken?q=oma: de groep personen bovenaan; Enter zet hetzelfde filter ---
    with page.expect_response(is_zoeken) as op_naam:
        page.goto("/zoeken?q=oma")
    assert [g["id"] for g in op_naam.value.json()["groups"]["people"]] == [oma]
    in_groep = page.get_by_role("region", name="Personen", exact=True).get_by_role(
        "link", name="Oma Ria (1)", exact=True
    )
    tab_to(page, in_groep, limit=20)
    with page.expect_response(is_zoeken) as op_persoon:
        page.keyboard.press("Enter")
    assert [h["node"]["name"] for h in op_persoon.value.json()["results"]] == ["foto-00000.webp"]
    expect(page).to_have_url(re.compile(f"/zoeken\\?person={oma}$"))

    page.goto("/fotos/personen")
    expect(page.get_by_role("heading", name="Personen", level=1)).to_be_visible()
    zoek = page.get_by_role("searchbox", name="Zoek een persoon", exact=True)
    tab_to(page, zoek, limit=60)
    page.keyboard.type("ria", delay=20)
    expect(page.get_by_role("link", name=re.compile(r"^Oma Ria"))).to_have_count(1)
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(f"/fotos/personen/{oma}$"))
    expect(page.get_by_role("heading", name="Oma Ria", level=1)).to_be_visible()
    raster = page.get_by_role("grid", name="Foto's van Oma Ria", exact=True)
    expect(raster.get_by_role("gridcell")).to_have_count(1)
    expect(raster.get_by_role("gridcell").first).to_have_attribute(
        "aria-label", re.compile(r"^foto-00000\.webp")
    )

    # --- het filter op /fotos: de persoon, een soort zonder treffers, wissen ---
    personen_vragen: list[str] = []
    page.on(
        "request", lambda r: personen_vragen.append(r.url) if "/api/v1/people" in r.url else None
    )
    page.goto("/fotos")
    tijdlijn = page.get_by_role("grid", name="Tijdlijn", exact=True)
    expect(tijdlijn.get_by_role("gridcell")).to_have_count(PHOTOS)
    filter_persoon = page.get_by_role("combobox", name="Persoon", exact=True)
    expect(filter_persoon).to_be_visible()
    # De balk Filters kwam met de tijdlijn: die schoof niet omlaag (review golf 2, web F)
    assert schuiven(page) <= MAX_SCHUIVEN, page.evaluate("() => window.__schuiven")
    tab_to(page, filter_persoon, limit=60)
    page.keyboard.type("oma", delay=20)
    expect(page.get_by_role("option", name="Oma Ria", exact=True)).to_be_visible()
    with page.expect_response(lambda r: "/api/v1/photos/months?" in r.url) as maanden:
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
    assert parse_qs(urlsplit(maanden.value.url).query)["person"] == [oma]
    assert sum(m["count"] for m in maanden.value.json()["months"]) == 1
    chip = page.get_by_role("button", name="Oma Ria uit het filter halen", exact=True)
    expect(chip).to_be_visible()
    expect(tijdlijn.get_by_role("gridcell")).to_have_count(1)
    expect(page.get_by_role("status").filter(has_text="1 filter aan")).to_be_visible()
    # Nooit in de adresbalk
    assert urlsplit(page.url).path == "/fotos" and not urlsplit(page.url).query

    soort = page.get_by_role("combobox", name="Soort", exact=True)
    tab_to(page, soort, limit=10)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    expect(soort).to_have_value("video")
    expect(page.get_by_text("Geen foto's die bij deze filters passen.", exact=True)).to_be_visible()
    wissen = page.get_by_role("button", name="Filters wissen", exact=True).first
    tab_to(page, wissen, limit=10)
    page.keyboard.press("Enter")
    expect(tijdlijn.get_by_role("gridcell")).to_have_count(PHOTOS)
    expect(filter_persoon).to_be_focused()
    assert not urlsplit(page.url).query
    # Alleen de getoonde personen: de verborgen pas als een gekozen persoon geen naam heeft (D)
    assert [urlsplit(u).query for u in personen_vragen] == ["hidden=0"], personen_vragen

    # --- een periode: een datum typen geeft één vraag, bij het verlaten van het veld (review
    # golf 2, web B; eerder één per cijfer van het jaar) ---
    vanaf = page.get_by_label("Vanaf", exact=True)
    tab_to(page, vanaf, limit=10)
    vragen: list[str] = []
    page.on("request", lambda r: vragen.append(r.url) if "/api/v1/photos/months" in r.url else None)
    page.keyboard.type("03032026")  # dag en maand gelijk: elke volgorde; de twee nieuwste foto's
    expect(vanaf).to_have_value("2026-03-03")
    assert vragen == []
    with page.expect_response(lambda r: "/api/v1/photos/months?" in r.url) as maanden:
        # In een datumveld gaat Tab eerst langs de delen (dag, maand, jaar); dan naar het
        # volgende veld (zoals in test_zoek_z4.py)
        for _ in range(4):
            if not vanaf.evaluate("(e) => e === document.activeElement"):
                break
            page.keyboard.press("Tab")
    assert parse_qs(urlsplit(maanden.value.url).query)["from"] == ["2026-03-03"]
    assert sum(m["count"] for m in maanden.value.json()["months"]) == 2
    expect(tijdlijn.get_by_role("gridcell")).to_have_count(2)
    expect(page.get_by_label("Tot en met", exact=True)).to_be_focused()
    assert len(vragen) == 1, vragen
    assert not urlsplit(page.url).query


# In het België van de kleine bronnen (api/tests/geo/bronnen.py), 1 km van Grenshoek
GRENSHOEK = (50.731, 5.0)


def maanden_vraag(r) -> bool:
    return "/api/v1/photos/months?" in r.url and r.request.method == "GET"


def vraag_van(r) -> dict[str, list[str]]:
    return parse_qs(urlsplit(r.url).query)


def test_plek_land_en_camera_op_fotos(server, user_factory, context_as, seeded):
    """I1 (S7, Keuze 43): de balk Filters op /fotos heeft Land, Plaats en Camera, met de filters
    place, country en camera van Z3 op GET /photos en /photos/months. Alleen het toetsenbord: Tab,
    de pijlen in een keuzelijst, typen en Enter (docs/fase-6/toetsenbord-z6.md).

    Vier foto's: twee in Amsterdam en één in Grenshoek (FUJIFILM X-T30), en een telefoonfoto in
    Utrecht (Apple iPhone 13). Land Nederland laat de drie in Nederland zien, en in Plaats alleen
    Amsterdam en Utrecht; Amsterdam twee. Land België haalt Amsterdam weer uit het filter (hij ligt
    daar niet). Camera telt pas bij Enter (typen geeft geen vraag), op
    de eerste woorden van "merk model"; hoofdletters maken niet uit. Filters wissen zet alles
    terug, met de focus in Persoon. Niets in de adresbalk, en de balk schuift de tijdlijn niet."""
    seeded(met_plaatsen)
    try:
        pia = user_factory(name="Pia Plek")
        ids = [
            upload(server, pia, f"amsterdam-{i}.jpg", F.foto_gps(lat, lon, zaad=f"pia{i}"))["id"]
            for i, (lat, lon) in enumerate(AMSTERDAM, start=1)
        ]
        ids.append(upload(server, pia, "grenshoek.jpg", F.foto_gps(*GRENSHOEK, zaad="pia-g"))["id"])
        ids.append(upload(server, pia, "telefoon.jpg", F.foto_draaiing6())["id"])
        wacht_op_plek(server, pia, *ids)
        lijst = server.call(pia, "GET", "/api/v1/photos/places", expect=200).json()["places"]
        plaats = {p["name"]: p for p in lijst}
        assert sorted(plaats) == ["Amsterdam", "Grenshoek", "Utrecht"], lijst
        assert [plaats[n]["country"] for n in ("Amsterdam", "Grenshoek", "Utrecht")] == [
            "NL",
            "BE",
            "NL",
        ]
        amsterdam = str(plaats["Amsterdam"]["id"])

        page = context_as(pia).new_page()
        page.add_init_script(SCHUIVEN)
        vragen: list[str] = []
        page.on(
            "request",
            lambda r: vragen.append(r.url) if "/api/v1/photos/months" in r.url else None,
        )
        page.goto("/fotos")
        tijdlijn = page.get_by_role("grid", name="Tijdlijn", exact=True)
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(4)
        land = page.get_by_role("combobox", name="Land", exact=True)
        plek = page.get_by_role("combobox", name="Plaats", exact=True)
        camera = page.get_by_role("textbox", name="Camera", exact=True)
        expect(land).to_be_visible()
        # Land en Plaats kwamen met de tijdlijn: die schoof niet omlaag
        assert schuiven(page) <= MAX_SCHUIVEN, page.evaluate("() => window.__schuiven")
        expect(land.locator("option")).to_have_text(["Alle landen", "België", "Nederland"])
        expect(plek.locator("option")).to_have_text(
            ["Alle plaatsen", "Amsterdam, North Holland", "Grenshoek, Flanders", "Utrecht"]
        )

        # --- Land: ↓ België (één foto), ↓ Nederland (drie) ---
        tab_to(page, land, limit=60)
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowDown")
        assert vraag_van(r.value) == {"country": ["BE"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(1)
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowDown")
        assert vraag_van(r.value) == {"country": ["NL"]}
        assert sum(m["count"] for m in r.value.json()["months"]) == 3
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(3)
        expect(page.get_by_role("status").filter(has_text="1 filter aan")).to_be_visible()
        # Een land maakt de lijst Plaatsen korter
        expect(plek.locator("option")).to_have_text(
            ["Alle plaatsen", "Amsterdam, North Holland", "Utrecht"]
        )

        # --- Plaats: ↓ Amsterdam (twee) ---
        page.keyboard.press("Tab")
        expect(plek).to_be_focused()
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowDown")
        assert vraag_van(r.value) == {"place": [amsterdam], "country": ["NL"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(2)
        expect(page.get_by_role("status").filter(has_text="2 filters aan")).to_be_visible()

        # --- Land ↑ België: Amsterdam ligt daar niet, dus hij gaat uit het filter (review I1,
        # W1); ↓ weer Nederland: de plaats komt niet terug ---
        page.keyboard.press("Shift+Tab")
        expect(land).to_be_focused()
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowUp")
        assert vraag_van(r.value) == {"country": ["BE"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(1)
        expect(plek).to_have_value("")
        expect(plek.locator("option")).to_have_text(["Alle plaatsen", "Grenshoek, Flanders"])
        expect(page.get_by_role("status").filter(has_text="1 filter aan")).to_be_visible()
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowDown")
        assert vraag_van(r.value) == {"country": ["NL"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(3)
        expect(plek).to_have_value("")

        # --- Plaats: ↓ Amsterdam, ↑ weer alle plaatsen ---
        page.keyboard.press("Tab")
        expect(plek).to_be_focused()
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowDown")
        assert vraag_van(r.value) == {"place": [amsterdam], "country": ["NL"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(2)
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("ArrowUp")
        assert vraag_van(r.value) == {"country": ["NL"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(3)

        # --- Camera: typen geeft geen vraag, Enter één; de eerste woorden, elke hoofdletter ---
        page.keyboard.press("Tab")
        expect(camera).to_be_focused()
        voor = len(vragen)
        page.keyboard.type("Apple iPhone", delay=20)
        page.wait_for_timeout(300)
        assert len(vragen) == voor, vragen[voor:]
        with page.expect_response(maanden_vraag) as r:
            page.keyboard.press("Enter")
        assert vraag_van(r.value) == {"country": ["NL"], "camera": ["Apple iPhone"]}
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(1)
        expect(tijdlijn.get_by_role("gridcell").first).to_have_attribute(
            "aria-label", re.compile(r"^telefoon\.jpg")
        )
        expect(page.get_by_role("status").filter(has_text="2 filters aan")).to_be_visible()
        assert len(vragen) == voor + 1, vragen[voor:]
        # Nooit in de adresbalk
        assert urlsplit(page.url).path == "/fotos" and not urlsplit(page.url).query

        # --- Filters wissen: alles terug, de focus in Persoon ---
        wissen = page.get_by_role("button", name="Filters wissen", exact=True).first
        tab_to(page, wissen, limit=10)
        with page.expect_response(lambda r: urlsplit(r.url).path == "/api/v1/photos/months"):
            page.keyboard.press("Enter")
        expect(tijdlijn.get_by_role("gridcell")).to_have_count(4)
        expect(page.get_by_role("combobox", name="Persoon", exact=True)).to_be_focused()
        expect(land).to_have_value("")
        expect(plek).to_have_value("")
        expect(camera).to_have_value("")
        assert not urlsplit(page.url).query
    finally:
        seeded(zonder_plaatsen)


def test_herinneringen_met_een_vaste_dag(server, fien, context_as):
    """De dag van de herinneringen komt van de test (?day=, een jaar na de nieuwste foto), nooit
    van de klok. Enter op een herinnering opent de viewer; "Deze dag verbergen" haalt hem weg."""
    nieuwste = server.call(fien, "GET", "/api/v1/photos", expect=200).json()["items"][0]
    d = nieuwste["taken_day"]
    dag = date(d // 10000, d // 100 % 100, d % 100)
    assert dag == date(2026, 5, 19)
    vandaag = dag.replace(year=dag.year + 1).isoformat()
    antwoord = server.call(
        fien, "GET", "/api/v1/photos/memories", params={"day": vandaag}, expect=200
    ).json()
    jaren = [(j["years_ago"], j["day"], [i["id"] for i in j["items"]]) for j in antwoord["years"]]
    assert jaren == [(1, dag.isoformat(), [nieuwste["id"]])]

    # page.route met een service worker ziet niet alles (Chrome 156): die staat hier uit
    context = context_as(fien, service_workers="block")

    def met_dag(route) -> None:
        url = urlsplit(route.request.url)
        if url.path == "/api/v1/photos/memories" and not url.query:
            route.continue_(url=f"{route.request.url}?day={vandaag}")
        else:
            route.continue_()

    context.route("**/api/v1/photos/memories*", met_dag)
    page = context.new_page()
    page.add_init_script(SCHUIVEN)
    vragen: list[str] = []
    page.on("request", lambda r: vragen.append(r.url) if "/photos/memories" in r.url else None)
    page.goto("/fotos")
    herinneringen = page.get_by_role("region", name="Herinneringen", exact=True)
    kop = herinneringen.get_by_role("heading", name="Vandaag, 1 jaar geleden", level=3)
    expect(kop).to_be_visible()
    expect(
        page.get_by_role("grid", name="Tijdlijn", exact=True).get_by_role("gridcell").first
    ).to_be_visible()
    # Filters en herinneringen kwamen met de tijdlijn: die schoof niet omlaag (review golf 2, F)
    assert schuiven(page) <= MAX_SCHUIVEN, page.evaluate("() => window.__schuiven")
    foto = herinneringen.get_by_role("button", name=re.compile(r"^foto-00000\.webp, "))
    # Het blok staat boven de tijdlijn en maakt die niet trager (e2e/perf/scroll.py): een jaar
    # buiten beeld kost niets, en een foto heeft een vaste maat zonder overflow: hidden (dat
    # maakt een beeld met afgeronde hoeken duur om te tekenen)
    stijl = foto.evaluate(
        "(b) => ({ jaar: getComputedStyle(b.closest('.memory-year')).contentVisibility,"
        " contain: getComputedStyle(b).contain, overflow: getComputedStyle(b).overflow })"
    )
    assert stijl == {"jaar": "auto", "contain": "strict", "overflow": "visible"}, stijl

    # Een filter verbergt het blok; zonder filter staat het er weer, zonder nieuwe vraag (review
    # golf 2, D: eerder vroeg het blok na Filters wissen alles opnieuw)
    soort = page.get_by_role("combobox", name="Soort", exact=True)
    tab_to(page, soort, limit=60)
    page.keyboard.press("ArrowDown")
    expect(soort).to_have_value("image")
    expect(herinneringen).to_have_count(0)
    page.keyboard.press("ArrowUp")
    expect(soort).to_have_value("")
    expect(kop).to_be_visible()
    assert len(vragen) == 1, vragen
    tab_to(page, foto, limit=60)
    page.keyboard.press("Enter")
    viewer = page.get_by_role("dialog", name="foto-00000.webp", exact=True)
    expect(viewer).to_be_visible()
    page.keyboard.press("Escape")
    expect(viewer).to_be_hidden()
    expect(foto).to_be_focused()

    verbergen = herinneringen.get_by_role("button", name="Deze dag verbergen", exact=True)
    page.keyboard.press("Shift+Tab")
    expect(verbergen).to_be_focused()
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/photos/memories/hide")
    ) as verborgen:
        page.keyboard.press("Enter")
    assert verborgen.value.status in (200, 201, 204), verborgen.value.text()
    expect(toast(page, "Deze dag komt niet meer in je herinneringen.")).to_be_visible()
    expect(herinneringen).to_have_count(0)
    regels = server.call(fien, "GET", "/api/v1/photos/memories/hide", expect=200).json()["hides"]
    assert regels == [{"kind": "day", "ref": dag.isoformat()}]

    # Een filter zonder treffers (de lege staat) en weer zonder filter: de verborgen dag komt
    # niet terug uit het eerste antwoord, en er is geen nieuwe vraag (nacontrole golf 2, D)
    tab_to(page, soort, limit=60)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    expect(soort).to_have_value("video")
    expect(page.get_by_text("Geen foto's die bij deze filters passen.", exact=True)).to_be_visible()
    page.keyboard.press("ArrowUp")
    page.keyboard.press("ArrowUp")
    expect(soort).to_have_value("")
    tijdlijn = page.get_by_role("grid", name="Tijdlijn", exact=True)
    expect(tijdlijn.get_by_role("gridcell").first).to_be_visible()
    twee_frames(page)
    expect(herinneringen).to_have_count(0)
    gevraagd = [u for u in vragen if urlsplit(u).path == "/api/v1/photos/memories"]
    assert len(gevraagd) == 1, vragen


def test_de_pagina_van_een_persoon_met_het_toetsenbord(server, fien, context_as):
    """De pagina van één persoon, alleen met het toetsenbord (review golf 2, G): de volgorde van
    Tab, F2 hernoemt, Verbergen (dan alleen nog onder "Verborgen personen tonen" op
    /fotos/personen), Niet in herinneringen, Samenvoegen in een dialoog met een combobox, het
    raster zoals een album (met Downloaden in de balk van de selectie), en Wissen (Shift+Delete:
    de focus op Annuleren, Esc annuleert; Enter op Wissen wist)."""
    items = server.call(fien, "GET", "/api/v1/photos", expect=200).json()["items"]
    for item, naam in ((items[0], "Anna"), (items[1], "Bert")):
        server.call(
            fien, "POST", f"/api/v1/files/{item['id']}/people", json={"name": naam}, expect=201
        )
    alle = server.call(fien, "GET", "/api/v1/people", params={"hidden": 0}, expect=200).json()
    ids = {p["name"]: p["id"] for p in alle["people"]}
    anna, bert = ids["Anna"], ids["Bert"]
    pad_anna = f"/api/v1/people/{anna}"

    page = context_as(fien).new_page()
    page.goto(f"/fotos/personen/{anna}")
    kop = page.get_by_role("heading", level=1)
    expect(kop).to_have_text("Anna")
    raster = page.get_by_role("grid", name="Foto's van Anna", exact=True)
    expect(raster.get_by_role("gridcell")).to_have_count(1)

    # --- de volgorde van Tab vanaf de kop (toetsenbord-z6.md) ---
    # 7-12: eerst de knop "Hoe werkt dit?" naast elke paginakop (plugin uitleg, standaard aan)
    kop.focus()
    volgorde = []
    for _ in range(8):
        page.keyboard.press("Tab")
        volgorde.append(page.evaluate(ACTIEF))
    assert volgorde[:7] == [
        "BUTTON Hoe werkt dit?",
        "BUTTON Hernoemen",
        "BUTTON Samenvoegen",
        "BUTTON Verbergen",
        "BUTTON Niet in herinneringen",
        "BUTTON Wissen",
        "A Alle personen",
    ], volgorde
    expect(raster.locator(FOCUSED)).to_be_focused()

    # --- F2: hernoemen ---
    page.keyboard.press("F2")
    dialoog = page.get_by_role("dialog", name="Hernoemen", exact=True)
    veld = dialoog.get_by_role("textbox", name="Naam", exact=True)
    expect(veld).to_be_focused()
    expect(veld).to_have_value("Anna")
    page.keyboard.press("Control+a")
    page.keyboard.type("Anna de Vries", delay=10)
    with page.expect_response(
        lambda r: r.request.method == "PATCH" and r.url.endswith(pad_anna)
    ) as hernoemd:
        page.keyboard.press("Enter")
    assert hernoemd.value.json()["name"] == "Anna de Vries"
    expect(dialoog).to_have_count(0)
    expect(kop).to_have_text("Anna de Vries")
    # De focus staat weer waar hij was: op de foto in het raster (nu met de nieuwe naam)
    raster = page.get_by_role("grid", name="Foto's van Anna de Vries", exact=True)
    expect(raster.locator(FOCUSED)).to_be_focused()

    # --- Verbergen: niet meer in de lijst, wel onder "Verborgen personen tonen" ---
    verbergen = page.get_by_role("button", name="Verbergen", exact=True)
    assert tab_to(page, verbergen, limit=10, back=True) == 4
    with page.expect_response(
        lambda r: r.request.method == "PATCH" and r.url.endswith(pad_anna)
    ) as verborgen:
        page.keyboard.press("Enter")
    assert verborgen.value.json()["hidden"] is True
    terug = page.get_by_role("button", name="Niet meer verbergen", exact=True)
    expect(terug).to_be_visible()
    expect(
        page.get_by_text("Verborgen: deze persoon staat niet in de lijst", exact=False)
    ).to_be_visible()

    lijst = page.get_by_role("link", name="Alle personen", exact=True)
    tab_to(page, lijst, limit=10)
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(r"/fotos/personen$"))
    kaarten = page.get_by_role("link", name=re.compile(r"^(Anna|Bert)"))
    expect(kaarten).to_have_count(1)
    expect(page.get_by_role("link", name=re.compile(r"^Bert"))).to_have_count(1)
    tonen = page.get_by_label("Verborgen personen tonen", exact=True)
    tab_to(page, tonen, limit=20)
    with page.expect_response(
        lambda r: r.request.method == "GET" and r.url.endswith("/api/v1/people?hidden=1")
    ) as ook_verborgen:
        page.keyboard.press("Space")
    assert [p["id"] for p in ook_verborgen.value.json()["people"]] == [anna]
    groep = page.get_by_role("region", name="Verborgen personen", exact=True)
    naar_anna = groep.get_by_role("link", name=re.compile(r"^Anna de Vries"))
    tab_to(page, naar_anna, limit=10)
    page.keyboard.press("Enter")
    expect(kop).to_have_text("Anna de Vries")
    terug = page.get_by_role("button", name="Niet meer verbergen", exact=True)
    tab_to(page, terug, limit=10)
    with page.expect_response(
        lambda r: r.request.method == "PATCH" and r.url.endswith(pad_anna)
    ) as zichtbaar:
        page.keyboard.press("Enter")
    assert zichtbaar.value.json()["hidden"] is False
    expect(page.get_by_role("button", name="Verbergen", exact=True)).to_be_visible()

    # --- Niet in herinneringen ---
    herinneringen = page.get_by_role("button", name="Niet in herinneringen", exact=True)
    tab_to(page, herinneringen, limit=10)
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith("/api/v1/photos/memories/hide")
    ) as uit:
        page.keyboard.press("Enter")
    assert uit.value.status in (200, 201, 204), uit.value.text()
    expect(
        toast(page, "Foto's met Anna de Vries komen niet meer in je herinneringen.")
    ).to_be_visible()
    expect(page.get_by_role("button", name="Weer in herinneringen", exact=True)).to_be_visible()
    regels = server.call(fien, "GET", "/api/v1/photos/memories/hide", expect=200).json()["hides"]
    assert regels == [{"kind": "person", "ref": anna}]

    # --- Samenvoegen: de combobox in het dialoog; Esc sluit eerst de lijst ---
    samenvoegen = page.get_by_role("button", name="Samenvoegen", exact=True)
    tab_to(page, samenvoegen, limit=10, back=True)
    page.keyboard.press("Enter")
    dialoog = page.get_by_role("dialog", name="Anna de Vries samenvoegen", exact=True)
    met = dialoog.get_by_role("combobox", name="Samenvoegen met", exact=True)
    expect(met).to_be_focused()
    page.keyboard.type("ber", delay=20)
    optie = dialoog.get_by_role("option", name="Bert", exact=True)
    expect(optie).to_be_visible()
    page.keyboard.press("Escape")
    expect(optie).to_have_count(0)
    expect(dialoog).to_be_visible()
    page.keyboard.press("ArrowDown")
    expect(optie).to_have_attribute("aria-selected", "true")
    page.keyboard.press("Enter")
    expect(met).to_have_value("Bert")
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url.endswith(f"{pad_anna}/merge")
    ) as samen:
        page.keyboard.press("Enter")
    assert samen.value.json()["id"] == bert
    expect(page).to_have_url(re.compile(f"/fotos/personen/{bert}$"))
    expect(kop).to_have_text("Bert")
    raster = page.get_by_role("grid", name="Foto's van Bert", exact=True)
    cellen = raster.get_by_role("gridcell")
    expect(cellen).to_have_count(2)

    # --- Het raster zoals een album: de pijlen, Enter opent de viewer (Esc terug), Spatie
    # selecteert, Mod+A alles; "Downloaden" in de balk van de selectie maakt een zip ---
    tab_to(page, raster.locator(FOCUSED), limit=10)
    expect(cellen.nth(0)).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(cellen.nth(1)).to_be_focused()
    page.keyboard.press("Enter")
    viewer = page.get_by_role("dialog", name="foto-00001.webp", exact=True)
    expect(viewer).to_be_visible()
    page.keyboard.press("Escape")
    expect(viewer).to_have_count(0)
    expect(cellen.nth(1)).to_be_focused()
    page.keyboard.press("Space")
    expect(cellen.nth(1)).to_have_attribute("aria-selected", "true")
    balk = page.get_by_role("toolbar", name="Selectie", exact=True)
    expect(balk.get_by_text("1 geselecteerd", exact=True)).to_be_visible()
    page.keyboard.press("ControlOrMeta+a")
    expect(balk.get_by_text("2 geselecteerd", exact=True)).to_be_visible()
    expect(cellen.nth(0)).to_have_attribute("aria-selected", "true")
    downloaden = balk.get_by_role("button", name="Downloaden", exact=True)
    tab_to(page, downloaden, limit=10)
    with page.expect_download() as zip_bert:
        page.keyboard.press("Enter")
    assert zip_bert.value.suggested_filename == "Bert.zip"
    with zipfile.ZipFile(zip_bert.value.path()) as zf:
        assert sorted(zf.namelist()) == ["foto-00000.webp", "foto-00001.webp"]
    page.keyboard.press("Escape")
    expect(balk).to_be_hidden()
    expect(raster.locator(FOCUSED)).to_be_focused()

    # --- Wissen: Shift+Delete vraagt eerst (focus op Annuleren, Esc annuleert) ---
    kop.focus()
    page.keyboard.press("Shift+Delete")
    vraag = page.get_by_role("dialog", name="Wissen", exact=True)
    expect(vraag.get_by_role("button", name="Annuleren", exact=True)).to_be_focused()
    page.keyboard.press("Escape")
    expect(vraag).to_have_count(0)
    expect(kop).to_have_text("Bert")
    wissen = page.get_by_role("button", name="Wissen", exact=True)
    tab_to(page, wissen, limit=10)
    page.keyboard.press("Enter")
    expect(vraag.get_by_role("button", name="Annuleren", exact=True)).to_be_focused()
    page.keyboard.press("Tab")
    expect(vraag.get_by_role("button", name="Wissen", exact=True)).to_be_focused()
    with page.expect_response(
        lambda r: r.request.method == "DELETE" and r.url.endswith(f"/api/v1/people/{bert}")
    ) as gewist:
        page.keyboard.press("Enter")
    assert gewist.value.status == 204, gewist.value.text()
    expect(page).to_have_url(re.compile(r"/fotos/personen$"))
    over = server.call(fien, "GET", "/api/v1/people", params={"hidden": 1}, expect=200).json()
    assert over["people"] == []
    # De foto's zelf blijven
    assert len(server.call(fien, "GET", "/api/v1/photos", expect=200).json()["items"]) == PHOTOS


def is_stand(r) -> bool:
    return r.request.method == "GET" and r.url.endswith("/api/v1/me/photo-settings")


def test_wissen_wacht_hooguit_3_s_en_vraagt_een_keer(server, fien, context_as):
    """Wissen op de pagina van een persoon (0.8.1, P2): tussen de toets en het dialoog zit GET
    /me/photo-settings (staan gezichten aan, dan noemt het dialoog ze). Hangt dat verzoek, dan komt
    het dialoog na SETTINGS_WAIT_MS (3 s) toch, met de zin van 0.8.0. Een tweede Shift+Delete in
    die tijd vraagt niets: één verzoek, één dialoog. Antwoordt de server, dan komt het dialoog
    meteen (ruim binnen die 3 s). Tot nu toe stond dit alleen als brontekst in een test (review
    integratie-2, C5)."""
    items = server.call(fien, "GET", "/api/v1/photos", expect=200).json()["items"]
    server.call(
        fien, "POST", f"/api/v1/files/{items[0]['id']}/people", json={"name": "Anna"}, expect=201
    )
    alle = server.call(fien, "GET", "/api/v1/people", expect=200).json()["people"]
    anna = alle[0]["id"]
    zin = "Anna verdwijnt van al je foto's. De foto's zelf blijven."

    # page.route met een service worker ziet niet alles (Chrome 156): die staat hier uit
    context = context_as(fien, service_workers="block")
    page = context.new_page()
    page.goto(f"/fotos/personen/{anna}")
    kop = page.get_by_role("heading", level=1)
    expect(kop).to_have_text("Anna")
    raster = page.get_by_role("grid", name="Foto's van Anna", exact=True)
    expect(raster.get_by_role("gridcell")).to_have_count(1)

    # Vanaf nu hangt GET /me/photo-settings: geen antwoord tot de test hem loslaat
    vast = []

    def houd(route) -> None:
        if route.request.method == "GET":
            vast.append(route)
        else:
            route.continue_()

    context.route("**/api/v1/me/photo-settings", houd)
    vraag = page.get_by_role("dialog", name="Wissen", exact=True)
    kop.focus()
    begin = time.monotonic()
    page.keyboard.press("Shift+Delete")
    page.keyboard.press("Shift+Delete")  # nog een keer, terwijl de eerste wacht
    expect(vraag).to_be_visible(timeout=10_000)
    gewacht = time.monotonic() - begin
    assert gewacht >= 2.9, gewacht
    assert len(vast) == 1  # het verzoek van de eerste toets; het hangt nog
    expect(page.get_by_role("dialog")).to_have_count(1)
    expect(vraag).to_contain_text(zin)
    expect(vraag).not_to_contain_text("gezichten")
    expect(vraag.get_by_role("button", name="Annuleren", exact=True)).to_be_focused()
    page.keyboard.press("Escape")
    expect(vraag).to_have_count(0)
    vast.pop().continue_()
    context.unroute("**/api/v1/me/photo-settings", houd)

    # Nu antwoordt de server: het dialoog komt meteen
    kop.focus()
    begin = time.monotonic()
    with page.expect_response(is_stand) as stand:
        page.keyboard.press("Shift+Delete")
    assert stand.value.status == 200
    expect(vraag).to_be_visible()
    snel = time.monotonic() - begin
    assert snel < 2.9, snel
    expect(page.get_by_role("dialog")).to_have_count(1)
    expect(vraag).to_contain_text(zin)
    expect(vraag.get_by_role("button", name="Annuleren", exact=True)).to_be_focused()
    page.keyboard.press("Escape")
    expect(vraag).to_have_count(0)
    expect(kop).to_have_text("Anna")
    # Niets gewist
    na = server.call(fien, "GET", "/api/v1/people", expect=200).json()["people"]
    assert [p["id"] for p in na] == [anna]


def test_account_fotos_gezichten_en_beeld_nog_niet(server, user_factory, context_as):
    """Zonder X2 en X3 weigert de API gezichten en zoeken op beeld (409): de reden staat onder
    het vinkje, het vinkje blijft uit, en de rest van het blok werkt gewoon."""
    gebruiker = user_factory(name="Fien Instellingen")
    page = context_as(gebruiker).new_page()
    page.goto("/account")
    blok = page.get_by_role("region", name="Foto's", exact=True)
    gezichten = blok.get_by_label("Gezichten herkennen", exact=True)
    expect(gezichten).not_to_be_checked()
    tab_to(page, gezichten, limit=60)
    with page.expect_response(patch_instellingen) as r1:
        page.keyboard.press("Space")
    assert r1.value.status == 409, r1.value.text()
    code = r1.value.json()["detail"]["code"]
    assert code == "faces_unavailable"
    expect(blok.get_by_role("alert")).to_have_count(1)
    expect(gezichten).not_to_be_checked()

    beeld = blok.get_by_label("Zoeken op beeld", exact=True)
    tab_to(page, beeld, limit=5)
    with page.expect_response(patch_instellingen) as r2:
        page.keyboard.press("Space")
    assert r2.value.status == 409, r2.value.text()
    assert r2.value.json()["detail"]["code"] == "beeld_not_installed"
    expect(blok.get_by_role("alert")).to_have_count(2)
    expect(beeld).not_to_be_checked()

    # De rest van het blok werkt door: herinneringen uit en weer aan
    herinneringen = blok.get_by_label("Herinneringen tonen op Foto's", exact=True)
    expect(herinneringen).to_be_checked()
    tab_to(page, herinneringen, limit=5, back=True)
    with page.expect_response(patch_instellingen) as r3:
        page.keyboard.press("Space")
    assert r3.value.status == 200 and r3.value.json()["memories"] is False
    expect(herinneringen).not_to_be_checked()
    stand = server.call(gebruiker, "GET", "/api/v1/me/photo-settings", expect=200).json()
    assert (stand["faces"], stand["beeld"], stand["memories"]) == ("uit", "uit", False)


def test_de_knop_zoeken_op_beeld(fien, context_as):
    """Keuze 81: /fotos heeft de knop "Zoeken op beeld" naar /zoeken?mode=image; daar staat de
    focus in het veld (sinds de samenvoeging met de pagina van Z4), met de plaatshouder van de
    stand beeld. Kent de server zoeken op beeld niet (de analyse uit), dan beschrijft het veld ook
    dat zoeken op beeld uitstaat (I1, R4; de zin sinds 0.8.1, I2)."""
    page = context_as(fien).new_page()
    page.goto("/fotos")
    knop = page.get_by_role("link", name="Zoeken op beeld", exact=True)
    expect(knop).to_have_attribute("href", "/zoeken?mode=image")
    tab_to(page, knop, limit=60)
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(r"/zoeken\?mode=image$"))
    veld = page.get_by_role("searchbox", name="Zoekwoorden", exact=True)
    expect(veld).to_be_focused()
    expect(veld).to_have_attribute(
        "placeholder", "Beschrijf de foto, bijvoorbeeld: hond op het strand"
    )
    # I1 (review R4): de beschrijving van het veld zegt zelf dat zoeken op beeld uitstaat, zonder
    # op de lazy chunk van BeeldResults te wachten (een verborgen zin in ImageHint)
    uit = "Zoeken op beeld staat uit op deze server. De beheerder kan het aanzetten."
    expect(veld).to_have_accessible_description(f"{uit} Zoekt in je eigen foto's. Druk op Enter.")
    expect(page.get_by_role("radio", name="Wat er op de foto staat", exact=True)).to_be_checked()
    # I1 (S8): zonder raster één zin zonder versienummer (sinds 0.8.1: dat het uitstaat). Zichtbaar
    # staat hij één keer (die van BeeldResults); de kopie voor de beschrijving is verborgen
    later = page.get_by_text(uit, exact=True)
    expect(later.filter(visible=True)).to_have_count(1)
