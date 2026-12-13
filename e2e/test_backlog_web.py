"""De backlog van 30-11 in de browser (BACKLOG punt 29): het linkoverzicht van de beheerder
(punt 22), afspraken en contacten maken, wijzigen en verwijderen (17, 18), taken (28),
favorieten (25), opmerkingen (33) en activiteit (32). De API-tests staan in api/tests; dit is
wat de knoppen doen."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from conftest import Account, Server, menu_link

pytestmark = pytest.mark.p6


def toast(page: Page, text: str) -> None:
    expect(
        page.get_by_role("region", name="Meldingen", exact=True).get_by_text(text)
    ).to_be_visible()


def confirm(page: Page, button: str) -> None:
    dialog = page.get_by_role("alertdialog").or_(page.get_by_role("dialog")).last
    dialog.get_by_role("button", name=button, exact=True).click()


def test_beheerder_trekt_een_openbare_link_in(
    browsers, server: Server, admin: Account, user_factory
) -> None:
    eva = user_factory(name="Eva Link")
    folder = server.call(
        eva, "POST", f"/api/v1/files/{eva.root_id}/folders", json={"name": "Vakantie"}
    ).json()["id"]
    r = server.call(
        eva, "POST", f"/api/v1/files/{folder}/links", json={"permission": "read", "label": "oma"}
    )
    assert r.status_code == 201, r.text
    token = r.json()["link"]["url"].rsplit("/", 1)[1]

    page = browsers.context_as(admin).new_page()
    page.goto("/beheer/beveiliging")
    block = page.get_by_role("region", name="Openbare links", exact=True)
    row = block.get_by_role("row").filter(has_text="Vakantie")
    expect(row).to_contain_text("Eva Link")
    expect(row).to_contain_text("oma")
    expect(row).not_to_contain_text(token)  # het adres zelf niet
    row.get_by_role("button", name="Intrekken: Vakantie", exact=True).click()
    confirm(page, "Intrekken")
    toast(page, 'Link naar "Vakantie" ingetrokken')
    expect(block.get_by_role("row").filter(has_text="Vakantie")).to_have_count(0)
    assert server.request("POST", "/api/v1/public/open", json={"token": token}).status_code == 404


def test_afspraak_contact_en_taak(browsers, user_factory) -> None:
    anna = user_factory(name="Anna Agenda")
    page = browsers.context_as(anna).new_page()
    page.goto("/agenda")
    # Bij het eerste bezoek maakten twee verzoeken tegelijk de eerste agenda: 500 (nu niet meer)
    expect(page.get_by_role("heading", name="Fout 500")).to_have_count(0)

    # Afspraak maken (vandaag), wijzigen en verwijderen
    page.get_by_role("button", name="Nieuwe afspraak", exact=True).click()
    dialog = page.get_by_role("dialog", name="Nieuwe afspraak", exact=True)
    dialog.get_by_label("Titel", exact=True).fill("Tandarts")
    dialog.get_by_label("Plaats", exact=True).fill("Gent")
    dialog.get_by_role("button", name="Bewaren", exact=True).click()
    expect(dialog).to_be_hidden()
    page.get_by_role("button", name="Tandarts", exact=True).click()
    dialog = page.get_by_role("dialog", name="Afspraak wijzigen", exact=True)
    expect(dialog.get_by_label("Plaats", exact=True)).to_have_value("Gent")
    dialog.get_by_label("Titel", exact=True).fill("Tandarts (controle)")
    dialog.get_by_role("button", name="Bewaren", exact=True).click()
    expect(page.get_by_role("button", name="Tandarts (controle)", exact=True)).to_be_visible()
    page.get_by_role("button", name="Tandarts (controle)", exact=True).click()
    dialog = page.get_by_role("dialog", name="Afspraak wijzigen", exact=True)
    dialog.get_by_role("button", name="Verwijderen", exact=True).click()
    confirm(page, "Verwijderen")
    expect(page.get_by_role("button", name="Tandarts (controle)", exact=True)).to_have_count(0)

    # Contact maken en wijzigen
    page.get_by_role("tab", name="Contacten", exact=True).click()
    page.get_by_role("button", name="Nieuw contact", exact=True).click()
    dialog = page.get_by_role("dialog", name="Nieuw contact", exact=True)
    dialog.get_by_label("Naam", exact=True).fill("Jarno")
    dialog.get_by_label("Telefoon", exact=True).fill("+32 470 00 00 00")
    dialog.get_by_role("button", name="Bewaren", exact=True).click()
    page.get_by_role("button", name="Jarno", exact=True).click()
    dialog = page.get_by_role("dialog", name="Contact wijzigen", exact=True)
    expect(dialog.get_by_label("Telefoon", exact=True)).to_have_value("+32 470 00 00 00")
    dialog.get_by_label("Organisatie", exact=True).fill("Thuis")
    dialog.get_by_role("button", name="Bewaren", exact=True).click()
    expect(dialog).to_be_hidden()

    # Taak toevoegen en afvinken
    page.get_by_role("tab", name="Taken", exact=True).click()
    page.get_by_label("Nieuwe taak", exact=True).fill("Melk kopen")
    page.get_by_role("button", name="Toevoegen", exact=True).click()
    box = page.get_by_role("checkbox", name="Melk kopen", exact=True)
    expect(box).not_to_be_checked()
    box.check()
    expect(box).to_be_checked()
    page.reload()
    page.get_by_role("tab", name="Taken", exact=True).click()
    expect(page.get_by_role("checkbox", name="Melk kopen", exact=True)).to_be_checked()


def test_favoriet_via_het_menu(browsers, server: Server, user_factory) -> None:
    bram = user_factory(name="Bram Ster")
    server.call(bram, "POST", f"/api/v1/files/{bram.root_id}/folders", json={"name": "Werk"})
    page = browsers.context_as(bram).new_page()
    page.goto("/")
    row = page.get_by_role("row").filter(has_text="Werk")
    row.click(button="right")
    page.get_by_role("menuitem", name="Aan favorieten toevoegen", exact=True).click()
    toast(page, '"Werk" staat bij je favorieten')
    page.get_by_role("link", name="Favorieten", exact=True).click()
    expect(page).to_have_url(re.compile(r"/favorieten$"))
    lijst = page.get_by_role("region", name="Favorieten", exact=True)
    expect(lijst.get_by_role("link", name="Werk", exact=True)).to_be_visible()
    lijst.get_by_role("button", name="Ster weghalen bij Werk", exact=True).click()
    expect(lijst.get_by_role("link", name="Werk", exact=True)).to_have_count(0)


def test_opmerking_en_activiteit(browsers, server: Server, user_factory) -> None:
    """Opmerkingen (punt 33) via het menu van een map, en de regel in Activiteit (punt 32)."""
    cas = user_factory(name="Cas Praat")
    server.call(cas, "POST", f"/api/v1/files/{cas.root_id}/folders", json={"name": "Reis"})
    page = browsers.context_as(cas).new_page()
    page.goto("/")
    row = page.get_by_role("row").filter(has_text="Reis")
    row.click(button="right")
    page.get_by_role("menuitem", name="Opmerkingen", exact=True).click()
    dialog = page.get_by_role("dialog", name="Opmerkingen bij Reis", exact=True)
    expect(dialog.get_by_text("Nog geen opmerkingen.")).to_be_visible()
    veld = dialog.get_by_role("textbox", name="Nieuwe opmerking", exact=True)
    expect(veld).to_be_focused()
    veld.fill("Vertrek om 8 uur")
    dialog.get_by_role("button", name="Plaatsen", exact=True).click()
    expect(dialog.get_by_text("Vertrek om 8 uur")).to_be_visible()
    expect(veld).to_have_value("")
    dialog.get_by_role("button", name="Weghalen", exact=True).click()
    toast(page, "Opmerking weggehaald")
    expect(dialog.get_by_text("Vertrek om 8 uur")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)

    # Het aantal in de lijst (punt 38): na een opmerking staat er een ballonnetje bij de rij
    expect(row.get_by_role("button", name=re.compile(r"opmerking"))).to_have_count(0)
    page.reload()
    row.click(button="right")
    page.get_by_role("menuitem", name="Opmerkingen", exact=True).click()
    dialog.get_by_role("textbox", name="Nieuwe opmerking", exact=True).fill("Paspoort mee")
    dialog.get_by_role("button", name="Plaatsen", exact=True).click()
    expect(dialog.get_by_text("Paspoort mee")).to_be_visible()
    page.keyboard.press("Escape")
    page.reload()
    mark = row.get_by_role("button", name="1 opmerking(en): openen", exact=True)
    mark.click()
    expect(dialog.get_by_text("Paspoort mee")).to_be_visible()
    page.keyboard.press("Escape")

    # Sneltoetsen (punt 57): C opent de opmerkingen van de gekozen map, A zijn activiteit. Kiezen
    # met een klik op de datum: één klik in de naamkolom opent de map (Jonas 8-12, rowEvents.ts)
    row.locator(".cell-date").click()
    page.keyboard.press("c")
    expect(dialog.get_by_text("Paspoort mee")).to_be_visible()
    page.keyboard.press("Escape")
    row.locator(".cell-date").click()
    page.keyboard.press("a")
    expect(page.get_by_role("heading", name="Activiteit: Reis", exact=True)).to_be_visible()
    page.go_back()

    page.get_by_role("link", name="Activiteit", exact=True).click()
    expect(page).to_have_url(re.compile(r"/activiteit$"))
    regel = page.get_by_role("listitem").filter(has_text="Reis")
    expect(regel).to_contain_text("Jij · toegevoegd")
    # Filteren (punt 39): alleen anderen geeft hier niets; de keuze blijft na herladen
    page.get_by_label("Wie", exact=True).select_option("others")
    expect(page.get_by_text("Nog geen activiteit.")).to_be_visible()
    page.reload()
    expect(page.get_by_label("Wie", exact=True)).to_have_value("others")
    page.get_by_label("Wie", exact=True).select_option("all")
    expect(regel).to_contain_text("Jij · toegevoegd")
    regel.get_by_role("link", name="Reis", exact=True).click()
    expect(page).to_have_url(re.compile(r"/map/[0-9a-f-]+$"))
    page.get_by_role("link", name="Activiteit", exact=True).click()
    expect(page).to_have_url(re.compile(r"/activiteit\?map=[0-9a-f-]+$"))
    expect(page.get_by_role("heading", name="Activiteit: Reis", exact=True)).to_be_visible()


def test_opmerking_vermelden(browsers, server: Server, user_factory) -> None:
    """@vermelden (punt 49): Mila typt @No, kiest Noor met Enter en plaatst; Noor krijgt een
    eigen melding en de naam staat in kleur in de opmerking."""
    mila = user_factory(name="Mila Meld")
    noor = user_factory(name="Noor Noemen")
    map_id = server.call(
        mila, "POST", f"/api/v1/files/{mila.root_id}/folders", json={"name": "Feest"}
    ).json()["id"]
    noor_id = server.call(noor, "GET", "/api/v1/auth/me").json()["id"]
    server.call(
        mila, "POST", f"/api/v1/files/{map_id}/shares",
        json={"user_id": noor_id, "permission": "read"}, expect=201,
    )  # fmt: skip
    page = browsers.context_as(mila).new_page()
    page.goto("/")
    page.get_by_role("row").filter(has_text="Feest").click(button="right")
    page.get_by_role("menuitem", name="Opmerkingen", exact=True).click()
    dialog = page.get_by_role("dialog", name="Opmerkingen bij Feest", exact=True)
    veld = dialog.get_by_role("textbox", name="Nieuwe opmerking", exact=True)
    expect(dialog.get_by_text("Typ @ en een naam")).to_be_visible()
    veld.press_sequentially("Wie brengt taart, @No")
    keuze = dialog.get_by_role("listbox", name="Iemand vermelden", exact=True)
    expect(keuze.get_by_role("option")).to_have_text(["@Noor Noemen"])
    veld.press("Enter")
    expect(veld).to_have_value("Wie brengt taart, @Noor Noemen ")
    expect(keuze).to_have_count(0)
    veld.press_sequentially("?")
    dialog.get_by_role("button", name="Plaatsen", exact=True).click()
    expect(dialog.locator(".comment-mention")).to_have_text("@Noor Noemen")
    items = server.call(noor, "GET", "/api/v1/notifications").json()["items"]
    assert [n["kind"] for n in items if n["kind"] in ("mention", "comment")] == ["mention"]


def test_agenda_zoeken(browsers, server: Server, user_factory) -> None:
    """Zoeken in de agenda (punt 58): een afspraak van volgend jaar vinden op titel en openen."""
    zara = user_factory(name="Zara Zoek")
    cal = server.call(zara, "GET", "/api/v1/agenda").json()["calendars"][0]["id"]
    server.call(
        zara, "POST", "/api/v1/agenda/events",
        json={"calendar_id": cal, "summary": "Tandarts controle", "location": "Gent",
              "start": "2030-03-14T09:00:00+01:00", "end": "2030-03-14T09:30:00+01:00"},
        expect=201,
    )  # fmt: skip
    page = browsers.context_as(zara).new_page()
    page.goto("/agenda")
    page.get_by_label("Zoeken in de agenda", exact=True).fill("tandarts")
    resultaten = page.get_by_role("region", name="Zoekresultaten", exact=True)
    expect(resultaten).to_contain_text("Gent")
    resultaten.get_by_role("button", name="Tandarts controle", exact=True).click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_label("Zoeken in de agenda", exact=True).fill("bestaatniet")
    expect(page.get_by_text("Niets gevonden op titel of plaats.")).to_be_visible()


def test_agenda_delen(browsers, user_factory) -> None:
    """Agenda's delen (punt 14): Dirk deelt zijn agenda om te bewerken met Els; Els ziet hem
    onder Met jou gedeeld en zet er een afspraak in, die Dirk dan ziet."""
    dirk = user_factory(name="Dirk Deelt")
    els = user_factory(name="Els Kijkt")
    page = browsers.context_as(dirk).new_page()
    page.goto("/agenda")
    page.get_by_role("tab", name="Verbinden", exact=True).click()
    page.get_by_role("button", name="Delen…", exact=True).first.click()
    groep = page.get_by_role("group", name="Persoonlijk delen", exact=True)
    expect(groep.get_by_text("Nog met niemand gedeeld.")).to_be_visible()
    groep.get_by_label("Mag").select_option("write")
    groep.get_by_label("Zoek iemand of een groep").fill("Els")
    groep.get_by_role("button", name=re.compile(r"^Els Kijkt")).click()
    toast(page, "Gedeeld met Els Kijkt")
    expect(groep.get_by_text("Els Kijkt (bewerken)")).to_be_visible()

    other = browsers.context_as(els).new_page()
    other.goto("/agenda")
    other.get_by_role("tab", name="Verbinden", exact=True).click()
    expect(other.get_by_text("Persoonlijk (van Dirk Deelt, bewerken)")).to_be_visible()
    other.get_by_role("tab", name="Agenda", exact=True).click()
    other.get_by_role("button", name="Nieuwe afspraak", exact=True).click()
    dialog = other.get_by_role("dialog", name="Nieuwe afspraak", exact=True)
    dialog.get_by_label("Agenda", exact=True).select_option(label="Persoonlijk (Dirk Deelt)")
    dialog.get_by_label("Titel", exact=True).fill("Etentje bij Els")
    dialog.get_by_role("button", name="Bewaren", exact=True).click()
    expect(dialog).to_be_hidden()

    page.get_by_role("tab", name="Agenda", exact=True).click()
    page.reload()
    expect(page.get_by_role("button", name="Etentje bij Els", exact=True)).to_be_visible()

    # Verlaten (punt 36): Els haalt hem zelf weg
    other.get_by_role("tab", name="Verbinden", exact=True).click()
    other.get_by_role("button", name="Verlaten", exact=True).click()
    toast(other, "Persoonlijk staat niet meer bij jou")
    expect(other.get_by_text("Met jou gedeeld")).to_be_hidden()


class _Feed:
    """Een nep-iCal-server in het eigen netwerk (BACKLOG punt 42): de tekst staat in `tekst`."""

    def __init__(self) -> None:
        import http.server
        import ipaddress
        import socket
        import threading

        # Het adres van deze machine in het eigen netwerk (geen pakket gaat weg: UDP zonder
        # sturen). Een runner zonder netwerkkaart heeft er geen: dan overslaan
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("10.255.255.255", 1))
            self.host = probe.getsockname()[0]
        except OSError:
            pytest.skip("geen netwerkkaart voor een adres in het eigen netwerk")
        finally:
            probe.close()
        ip = ipaddress.ip_address(self.host)
        if ip.is_loopback or ip.is_global:
            pytest.skip(f"geen adres in het eigen netwerk ({self.host})")
        feed = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                body = feed.tekst.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/calendar; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args) -> None:
                pass

        self.tekst = ""
        self.httpd = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        self.url = f"http://{self.host}:{self.httpd.server_port}/feestdagen.ics"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def zet(self, *events: tuple[str, str, str]) -> None:
        body = "".join(
            f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTART;VALUE=DATE:{day}\r\nSUMMARY:{title}\r\n"
            "END:VEVENT\r\n"
            for uid, day, title in events
        )
        self.tekst = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//e2e//NL\r\nX-WR-CALNAME:Feestdagen\r\n"
            f"{body}END:VCALENDAR\r\n"
        )


def test_abonneren_verversen_opzeggen(browsers, admin: Account, user_factory) -> None:
    """Agenda-abonnementen (punt 34, e2e punt 42): de beheerder abonneert op een adres in het
    eigen netwerk, ververst en zegt op; een gewone gebruiker mag dat adres niet, en de beheerder
    ziet het abonnement onder Beveiliging (punt 40)."""
    feed = _Feed()
    try:
        feed.zet(("kerst", "20261225", "Kerstmis"), ("nj", "20270101", "Nieuwjaar"))
        page = browsers.context_as(admin).new_page()
        page.goto("/agenda")
        page.get_by_role("tab", name="Verbinden", exact=True).click()
        page.get_by_label("Adres van de agenda").fill(feed.url)
        page.get_by_role("button", name="Abonneren", exact=True).click()
        toast(page, "Geabonneerd op Feestdagen (2 items)")
        rij = (
            page.get_by_role("listitem")
            .filter(has_text="Feestdagen")
            .filter(has=page.get_by_role("button", name="Opzeggen", exact=True))
        )
        expect(rij).to_contain_text("2")

        feed.zet(("kerst", "20261225", "Kerstmis"), ("nj", "20270101", "Nieuwjaar"),
                 ("pasen", "20270328", "Pasen"))  # fmt: skip
        rij.get_by_role("button", name="Nu verversen", exact=True).click()
        toast(page, "Ververst")
        expect(rij).to_contain_text("3")

        # De beheerder ziet het onder Beveiliging
        beheer = browsers.context_as(admin).new_page()
        beheer.goto("/beheer/beveiliging")
        blok = beheer.get_by_role("region", name="Agenda-abonnementen")
        expect(blok.get_by_role("cell", name=re.compile(r"^Feestdagen"))).to_be_visible()

        # Een gewone gebruiker: geen adres in het eigen netwerk
        gewoon = browsers.context_as(user_factory(name="Gewone Gert")).new_page()
        gewoon.goto("/agenda")
        gewoon.get_by_role("tab", name="Verbinden", exact=True).click()
        gewoon.get_by_label("Adres van de agenda").fill(feed.url)
        gewoon.get_by_role("button", name="Abonneren", exact=True).click()
        expect(gewoon.get_by_role("alert")).to_be_visible()

        rij.get_by_role("button", name="Opzeggen", exact=True).click()
        toast(page, "Abonnement op Feestdagen opgezegd")
        expect(rij).to_have_count(0)
    finally:
        feed.httpd.shutdown()


def test_versies_vergelijken(browsers, server: Server, user_factory) -> None:
    """Versies van een tekstbestand vergelijken (punt 44): Vergelijken naast een eerdere versie
    toont wat weg ging en wat erbij kwam, naast elkaar."""
    ida = user_factory(name="Ida Tekst")

    def upload(data: bytes) -> str:
        r = server.call(
            ida, "PUT", f"/api/v1/files/{ida.root_id}/upload",
            params={"name": "plan.txt", "conflict": "replace"}, content=data, expect=(200, 201),
        )  # fmt: skip
        return r.json()["id"]

    upload(b"boodschappen\nmelk\nbrood\nkaas\n")
    upload(b"boodschappen\nmelk\nkrentenbrood\nkaas\neieren\n")
    page = browsers.context_as(ida).new_page()
    page.goto("/")
    row = page.get_by_role("row").filter(has_text="plan.txt")
    row.click(button="right")
    page.get_by_role("menuitem", name=re.compile(r"^Versies")).click()
    versies = page.get_by_role("dialog", name="Versies van plan.txt", exact=True)
    versies.get_by_role("button", name=re.compile(r"^Versie van .* vergelijken met nu$")).click()
    diff = page.get_by_role("dialog", name="plan.txt: versie en nu", exact=True)
    expect(diff.get_by_role("status")).to_have_text("2 regel(s) erbij, 1 eraf")
    expect(diff.locator("td.diff-del")).to_have_text(["weg: brood"])
    expect(diff.locator("td.diff-add")).to_have_text(["erbij: krentenbrood", "erbij: eieren"])
    diff.get_by_role("button", name="Sluiten", exact=True).last.click()
    expect(diff).to_have_count(0)
    expect(versies).to_be_visible()


def test_vandaag(browsers, server: Server, user_factory) -> None:
    """De pagina Vandaag (punt 46): de taken van vandaag en de laatste bestanden; met het vinkje
    is het de eerste pagina na het inloggen."""
    from datetime import date

    vera = user_factory(name="Vera Vandaag")
    server.call(
        vera, "PUT", f"/api/v1/files/{vera.root_id}/upload",
        params={"name": "agenda-notities.txt"}, content=b"x", expect=201,
    )  # fmt: skip
    cal = server.call(vera, "GET", "/api/v1/agenda").json()["calendars"][0]["id"]
    server.call(
        vera, "POST", "/api/v1/agenda/tasks",
        json={"calendar_id": cal, "summary": "Vuilnis buiten", "due": date.today().isoformat()},
        expect=201,
    )  # fmt: skip
    context = browsers.context_as(vera)
    page = context.new_page()
    page.goto("/")
    menu_link(page, "Vandaag").click()
    expect(page).to_have_url(re.compile(r"/vandaag$"))
    taken = page.get_by_role("region", name="Taken", exact=True)
    expect(taken.get_by_text("Vuilnis buiten")).to_be_visible()
    # Afvinken (punt 48): de taak blijft doorgestreept staan en is af op de server
    taken.get_by_label("Vuilnis buiten").check()
    expect(page.get_by_text("Vuilnis buiten is af").first).to_be_visible()
    [taak] = server.call(vera, "GET", "/api/v1/agenda/tasks").json()
    assert taak["done"] is True
    bestanden = page.get_by_role("region", name="Laatste bestanden", exact=True)
    expect(bestanden.get_by_role("link", name="agenda-notities.txt")).to_be_visible()
    expect(page.get_by_text("Geen afspraken vandaag.")).to_be_visible()
    # Lege lijst met een knop (UX 1-12); het vinkje staat sinds 1-12 bij Account
    expect(page.get_by_role("link", name="Afspraak toevoegen", exact=True)).to_be_visible()
    page.get_by_role("link", name=re.compile("Account → Taal en weergave")).click()
    vinkje = page.get_by_label("Open Vandaag als eerste pagina na het inloggen (in deze browser)")
    vinkje.check()
    expect(vinkje).to_be_checked()
    page.reload()
    expect(vinkje).to_be_checked()
