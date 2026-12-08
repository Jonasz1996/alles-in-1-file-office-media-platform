"""Testronde 8/12 (voorstel van Jonas): de tabbladbalk. Vaste categorieën met een mega-menu
(Thuis en Studio met koppen; Jonas 8-12: Werkplaats werd Studio en Tools, de Browser een
eigen tabblad, Gaming een tabblad van Games, Inzichten in Beheer; later die dag Camera's een eigen
tabblad, Video weer Films en Series, Tools één link met tabbladen), favorieten rechts in de balk
(per gebruiker bewaard, hooguit 6),
een launcher met alle apps (de knop naast het zoekveld en Ctrl+K), Beheer in het accountmenu en op
een telefoon een onderbalk met je favorieten en Alles. Een plugin die uit staat, staat nergens.
Te smal voor de favorieten met hun naam: alleen de iconen, en wat dan nog niet past valt weg; de
categorieën worden nooit afgeknipt zolang er favorieten zijn om weg te laten."""

from __future__ import annotations

import re
from typing import Any

from playwright.sync_api import expect

from conftest import account_item

API = "/api/v1"
# De knoppen met een mega-menu; de Browser en Camera's zijn een gewone link (één onderdeel), Tools
# ook (de tools staan daar als tabbladen)
CATEGORIEEN = ["Start", "Bestanden", "Communicatie", "Media", "Thuis", "Studio"]
ZES = ["budget", "taken", "recepten", "boodschappen", "websites", "browser"]

# Hoe de balk erbij staat: scrollen de categorieën, hoeveel favorieten zie je, valt er een half
# buiten de balk
BALK = """() => {
  const menu = document.querySelector('#hoofdmenu');
  const favs = document.querySelector('.nav-favorites');
  const box = favs.getBoundingClientRect();
  const shown = [...favs.children].filter((a) => !a.hidden);
  return {
    scrolls: menu.scrollWidth > menu.clientWidth + 1,
    shown: shown.length,
    cut: shown.some((a) => a.getBoundingClientRect().right > box.right + 1),
    fit: favs.dataset.fit || null,
  };
}"""


NODIG = ["budget", "taken", "thuis-recepten", "boodschappen", "websites", "chromium", "mail"]
NODIG += ["gesprekken", "camera", "sport", "games", "gaming", "opnsense", "inzichten"]


def zet(server: Any, admin: Any, plugin: str, on: bool) -> None:
    verb = "enable" if on else "disable"
    server.call(admin, "POST", f"{API}/admin/plugins/{plugin}/{verb}", expect=200)


def test_tabbladbalk_menu_launcher_en_favorieten(server: Any, admin: Any, browsers: Any) -> None:
    # De server is van de hele sessie: na afloop staan de plugins en de favorieten weer zoals ze
    # waren (Beheer → Plugins rekent op een verse installatie)
    lijst = server.call(admin, "GET", f"{API}/admin/plugins", expect=200).json()["plugins"]
    was = {p["id"]: p["enabled"] for p in lijst if p["id"] in NODIG}
    try:
        for plugin in NODIG:
            zet(server, admin, plugin, True)
        balk(server, admin, browsers)
    finally:
        for plugin, on in was.items():
            zet(server, admin, plugin, on)
        server.call(admin, "PUT", f"{API}/menu", json={"favorites": []}, expect=200)


def balk(server: Any, admin: Any, browsers: Any) -> None:
    # Full HD (Jonas 8-12: Camera's en Tools als link maken de balk breder dan bij 1600)
    page = browsers.context_as(admin, viewport={"width": 1920, "height": 900}).new_page()
    page.goto("/vandaag")
    nav = page.get_by_role("navigation", name="Hoofdmenu")
    expect(nav.locator(":scope > .nav-group > button")).to_have_text(CATEGORIEEN)
    # Beheer en Apps staan in het accountmenu, niet meer in de balk
    expect(nav.get_by_role("link", name="Beheer", exact=True)).to_have_count(0)
    expect(page.get_by_role("navigation", name="Favorieten")).to_have_count(0)

    # De Browser en Camera's: een eigen tabblad, gewoon een link in de balk
    expect(nav.locator(":scope > a", has_text=re.compile("^Browser$"))).to_have_count(1)
    expect(nav.locator(":scope > a", has_text=re.compile("^Camera's$"))).to_have_count(1)
    # (Films en Series in Media: e2e/test_media_soorten.py, met media aan)

    # Studio: Studio bovenaan, de editors per soort (Diagrammen bij Documenten)
    nav.get_by_role("button", name="Studio", exact=True).click()
    expect(nav.locator(".nav-loose").get_by_role("link")).to_have_text(["Studio"])
    documenten = page.get_by_role("group", name="Documenten", exact=True)
    expect(documenten.get_by_role("link", name="Diagrammen", exact=True)).to_be_visible()
    page.keyboard.press("Escape")

    # Tools: één link; op /tools de tabbladen met de overzichten en de tool-plugins die aan staan
    nav.locator(":scope > a", has_text=re.compile("^Tools$")).click()
    expect(page).to_have_url(re.compile(r"/tools(/[a-z-]+)?$"))
    tools = page.get_by_role("navigation", name="Tools", exact=True)
    expect(tools.get_by_role("link").first).to_have_text("Converteren")
    for naam in ("IT-tools", "PDF-tools", "OPNsense", "Websites"):
        expect(tools.get_by_role("link", name=naam, exact=True)).to_be_visible()
    tools.get_by_role("link", name="OPNsense", exact=True).click()
    expect(page).to_have_url(re.compile(r"/opnsense$"))
    expect(tools.get_by_role("link", name="OPNsense", exact=True)).to_have_attribute(
        "aria-current", "page"
    )
    expect(nav.locator(":scope > a", has_text=re.compile("^Tools$"))).to_have_attribute(
        "aria-current", "page"
    )

    # Gaming is een tabblad van Games (Media): beide pagina's tonen de tabbladen
    page.goto("/gaming")
    tabs = page.get_by_role("navigation", name="Games")
    expect(tabs.get_by_role("link")).to_have_text(["Bibliotheek", "Streamen"])
    expect(tabs.get_by_role("link", name="Streamen")).to_have_attribute("aria-current", "page")
    expect(nav.get_by_role("button", name="Media", exact=True)).to_have_class(re.compile("current"))
    tabs.get_by_role("link", name="Bibliotheek").click()
    expect(page).to_have_url(re.compile(r"/games$"))

    # Inzichten staat niet meer in het menu, wel in Beheer (ook /inzichten gaat daarheen)
    page.keyboard.press("Control+k")
    launcher = page.get_by_role("dialog", name="Alle apps")
    page.keyboard.type("inzicht")
    expect(launcher.get_by_text("Geen app gevonden.")).to_be_visible()
    page.keyboard.press("Escape")
    page.goto("/inzichten")
    expect(page).to_have_url(re.compile(r"/beheer/inzichten$"))
    beheer = page.get_by_role("navigation", name="Onderdelen van beheer")
    expect(beheer.get_by_role("link", name="Inzichten", exact=True)).to_have_attribute(
        "aria-current", "page"
    )
    expect(page.get_by_role("navigation", name="Dashboards")).to_be_visible()
    page.goto("/vandaag")

    # Het mega-menu van Thuis: koppen Huishouden, Keuken en Geld
    nav.get_by_role("button", name="Thuis", exact=True).click()
    keuken = page.get_by_role("group", name="Keuken", exact=True)
    expect(keuken.get_by_role("link")).to_have_text(["Recepten", "Boodschappen"])
    page.get_by_role("group", name="Geld", exact=True).get_by_role("link", name="Budget").click()
    expect(page).to_have_url(re.compile(r"/budget$"))
    expect(nav.get_by_role("button", name="Thuis", exact=True)).to_have_class(re.compile("current"))

    # Ctrl+K: de launcher, zoeken en Enter opent de eerste app die past
    page.keyboard.press("Control+k")
    launcher = page.get_by_role("dialog", name="Alle apps")
    expect(launcher).to_be_visible()
    expect(launcher.get_by_role("searchbox")).to_be_focused()
    page.keyboard.type("recep")
    expect(launcher.get_by_role("list", name="Gevonden apps").get_by_role("link")).to_have_text(
        ["Recepten"]
    )
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile(r"/thuis/recepten$"))
    expect(launcher).to_have_count(0)

    # Vastpinnen met de ster: rechts in de balk, bewaard op de server
    page.get_by_role("button", name="Alle apps", exact=True).click()
    recent = launcher.get_by_role("list", name="Recent gebruikt").get_by_role("link")
    expect(recent.first).to_have_text("Recepten")
    launcher.get_by_role("button", name="Budget vastpinnen in de balk").first.click()
    los = launcher.get_by_role("button", name="Budget losmaken uit de balk").first
    expect(los).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    favorieten = page.get_by_role("navigation", name="Favorieten")
    favorieten.get_by_role("link", name="Budget").click()
    expect(page).to_have_url(re.compile(r"/budget$"))
    assert server.call(admin, "GET", f"{API}/menu", expect=200).json() == {"favorites": ["budget"]}

    # Hooguit zes: een zevende kan niet (een melding)
    server.call(admin, "PUT", f"{API}/menu", json={"favorites": ZES}, expect=200)
    page.reload()
    expect(favorieten.get_by_role("link")).to_have_count(6)
    page.keyboard.press("Control+k")
    launcher.get_by_role("button", name="Taken losmaken uit de balk").first.wait_for()
    launcher.get_by_role("button", name="Tools vastpinnen in de balk").first.click()
    melding = "Je kunt hooguit 6 apps vastpinnen. Maak er eerst een los."
    expect(page.get_by_role("region", name="Meldingen").get_by_text(melding)).to_be_visible()
    page.keyboard.press("Escape")

    # Breed: alle zes met hun naam. Smal: alleen iconen, niets half afgeknipt, en de categorieën
    # scrollen pas als er geen favoriet meer over is. Weer breed: weer met namen
    page.set_viewport_size({"width": 2560, "height": 900})
    page.wait_for_function("() => !document.querySelector('.nav-favorites').dataset.fit")
    balk = page.evaluate(BALK)
    assert balk == {"scrolls": False, "shown": 6, "cut": False, "fit": None}, balk
    expect(favorieten.get_by_text("Boodschappen", exact=True)).to_be_visible()
    page.set_viewport_size({"width": 1100, "height": 900})
    page.wait_for_function("() => document.querySelector('.nav-favorites').dataset.fit === 'icons'")
    balk = page.evaluate(BALK)
    assert not balk["cut"] and (not balk["scrolls"] or balk["shown"] == 0), balk
    page.set_viewport_size({"width": 2560, "height": 900})
    page.wait_for_function("() => !document.querySelector('.nav-favorites').dataset.fit")

    # Beheer in het accountmenu
    account_item(page, "Beheer").click()
    expect(page).to_have_url(re.compile(r"/beheer"))

    # Een telefoon: onderbalk met de eerste vier favorieten en Alles
    page.set_viewport_size({"width": 390, "height": 844})
    onder = page.get_by_role("navigation", name="Snelkoppelingen")
    expect(onder.get_by_role("link")).to_have_text(["Budget", "Taken", "Recepten", "Boodschappen"])
    expect(page.get_by_role("button", name="Alle apps", exact=True)).to_be_hidden()
    onder.get_by_role("button", name="Alles", exact=True).click()
    expect(launcher).to_be_visible()
    page.keyboard.press("Escape")

    # Een plugin uit: nergens meer, ook niet als favoriet
    server.call(admin, "POST", f"{API}/admin/plugins/budget/disable", expect=200)
    page.set_viewport_size({"width": 1920, "height": 900})
    page.goto("/vandaag")
    expect(favorieten.get_by_role("link")).to_have_count(5)
    expect(favorieten.get_by_role("link", name="Budget")).to_have_count(0)
    page.keyboard.press("Control+k")
    page.keyboard.type("budget")
    expect(launcher.get_by_text("Geen app gevonden.")).to_be_visible()
