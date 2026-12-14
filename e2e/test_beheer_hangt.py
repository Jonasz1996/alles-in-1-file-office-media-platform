"""8/12 (live 112948d8): "als ik naar Plugins ga blijft het laden, en dan blijft alles laden".
In het Network-tabblad: alles pending, ook de pagina zelf, en elke ronde (en elke keer dat Jonas
terugkwam in het tabblad) een nieuwe aanvraag voor de plugins-lijst en de downloadbalk terwijl de
vorige nog liep. Bij een trage server stapelden die zich op tot de browser geen verbinding meer
vrij had (hooguit 6 per site). Nu: hooguit één tegelijk, na 20 s afgebroken met een melding en
Opnieuw proberen, en weg van de pagina wordt hij afgebroken (admin/usePolling.ts)."""

from __future__ import annotations

from typing import Any

from playwright.sync_api import expect

LIST = "/api/v1/admin/plugins"


def test_een_hangende_pluginslijst_stapelt_niet_op(admin: Any, browsers: Any) -> None:
    page = browsers.context_as(admin, viewport={"width": 1400, "height": 900}).new_page()
    started: list[Any] = []
    aborted: list[Any] = []
    held: list[Any] = []

    def is_list(request: Any) -> bool:
        return request.url.split("?", 1)[0].endswith(LIST)

    page.on("request", lambda r: is_list(r) and started.append(r))
    page.on("requestfailed", lambda r: is_list(r) and aborted.append(r))
    # De server "hangt": geen antwoord op de lijst
    page.route(f"**{LIST}", lambda route: held.append(route))
    page.clock.install()
    page.goto("/beheer/plugins")
    expect(page.get_by_role("status").filter(has_text="Laden")).to_be_visible(timeout=15_000)

    # Terug in het tabblad (zoals Jonas van venster wisselde) en tijd die verstrijkt: geen
    # tweede aanvraag zolang de eerste loopt
    for _ in range(3):
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
    page.clock.run_for(15_000)
    assert len(started) == 1, [r.url for r in started]

    # Na 20 s: afgebroken (de verbinding komt vrij), met een melding en Opnieuw proberen
    page.clock.run_for(6_000)
    alert = page.get_by_role("alert").filter(has_text="niet binnen 20 seconden")
    expect(alert).to_be_visible()
    page.wait_for_timeout(200)
    assert len(aborted) == 1, "de hangende aanvraag werd niet afgebroken"

    # De server antwoordt weer: Opnieuw proberen toont de lijst
    page.unroute(f"**{LIST}")
    alert.get_by_role("button", name="Opnieuw proberen").click()
    expect(page.locator(".plugin-card").first).to_be_visible(timeout=15_000)
    assert len(started) == 2


def test_weg_van_plugins_breekt_de_aanvraag_af(admin: Any, browsers: Any) -> None:
    page = browsers.context_as(admin, viewport={"width": 1400, "height": 900}).new_page()
    aborted: list[Any] = []
    held: list[Any] = []
    page.on(
        "requestfailed",
        lambda r: r.url.split("?", 1)[0].endswith(LIST) and aborted.append(r),
    )
    page.route(f"**{LIST}", lambda route: held.append(route))
    page.goto("/beheer/plugins")
    expect(page.get_by_role("status").filter(has_text="Laden")).to_be_visible(timeout=15_000)
    assert len(held) == 1

    # Naar een ander tabblad van Beheer: de aanvraag die nog liep, gaat dicht
    page.locator("nav.tabs").get_by_role("link", name="Gebruikers", exact=True).click()
    expect(page).to_have_url(f"{browsers.server.url}/beheer/gebruikers")
    page.wait_for_timeout(300)
    assert len(aborted) == 1, "de aanvraag van Plugins bleef openstaan"


def test_een_stroom_voor_alle_tabbladen(admin: Any, browsers: Any, server: Any) -> None:
    """Elk tabblad hield een eigen stroom /api/v1/events open: met een paar tabbladen waren de 6
    verbindingen van Chromium op. Nu verbindt één tabblad en krijgen de andere de gebeurtenissen
    via een BroadcastChannel; gaat dat tabblad dicht, dan neemt een ander het over."""
    context = browsers.context_as(admin, viewport={"width": 1400, "height": 900})
    streams: list[Any] = []
    context.on(
        "request",
        lambda r: r.url.split("?", 1)[0].endswith("/api/v1/events") and streams.append(r),
    )
    pages = []
    for _ in range(3):
        page = context.new_page()
        page.goto("/")
        expect(page.locator("main")).to_be_visible(timeout=15_000)
        pages.append(page)
    pages[-1].wait_for_timeout(1500)
    assert len(streams) == 1, [r.frame.page for r in streams]

    # Een gebeurtenis komt in elk tabblad aan (de map verschijnt live in de lijst)
    home = server.call(admin, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    server.call(
        admin,
        "POST",
        f"/api/v1/files/{home}/folders",
        json={"name": "Live in elk tabblad"},
        expect=201,
    )
    for page in pages:
        expect(page.get_by_text("Live in elk tabblad")).to_be_visible(timeout=10_000)

    # Het tabblad met de stroom gaat dicht: een ander verbindt, de rest blijft live
    pages[0].close()
    deadline = 50
    while len(streams) < 2 and deadline:
        pages[1].wait_for_timeout(100)
        deadline -= 1
    assert len(streams) == 2
    server.call(
        admin, "POST", f"/api/v1/files/{home}/folders", json={"name": "Na het sluiten"}, expect=201
    )
    for page in pages[1:]:
        expect(page.get_by_text("Na het sluiten")).to_be_visible(timeout=10_000)
