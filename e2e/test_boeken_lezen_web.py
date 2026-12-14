"""Boeken deel 2 in de browser (13-12): een EPUB lezen in de lezer van de app. Het boek staat in
een iframe zonder scripts; wat erin komt is opnieuw opgebouwd (geen script, formulier, frame of
event-attribuut; plaatjes als blob uit het boek; links via de lezer) en de CSS van het boek komt
als opgebouwd stylesheet, zonder dat de CSP van de app iets weigert. Waar je bent gaat naar de
server (verder lezen na herladen), aan het eind zet *Gelezen* het boek in Mijn boeken, en op de
pagina van het boek staan status en sterren. Luisteren, OPDS, de e-reader en het overnemen uit
Goodreads doen de API-tests (api/tests/test_boeken_lezen.py)."""

from __future__ import annotations

import base64
import io
import re
import time
import zipfile
from typing import Any

from playwright.sync_api import expect

from media_harness import open_app

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
FILL = "".join(f"<p>Regel {i}: de Dood neemt een leerling aan en dat gaat niet goed.</p>" for i in range(80))


def _xhtml(title: str, body: str, head: str = "") -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="nl">'
        f"<head><title>{title}</title>{head}</head><body class=\"boek\">{body}</body></html>"
    )


def epub() -> bytes:
    """Een klein maar echt EPUB 3: drie hoofdstukken, een nav, CSS met @import, een plaatje, en
    alles wat de lezer niet mag doorlaten."""
    one = _xhtml(
        "Een",
        '<h1 id="begin">Hoofdstuk een</h1>'
        '<p class="rood" onclick="document.title=\'klik\'">Rode tekst</p>'
        '<p id="groen" style="color: rgb(0, 128, 0)">Groene tekst</p>'
        '<p><img src="img.png" alt="plaatje"/></p>'
        '<p><a id="naar2" href="ch2.xhtml#midden">Naar twee</a> '
        '<a id="buiten" href="https://example.com/x">Buiten</a> '
        '<a id="js" href="javascript:document.title=\'js\'">Script</a></p>'
        '<form action="https://example.com/post"><input name="x"/></form>'
        '<iframe src="https://example.com/"></iframe>' + FILL,
        head='<link rel="stylesheet" type="text/css" href="style.css"/>'
        "<script>document.title='GEHACKT'</script>"
        "<style>.blauw { color: rgb(0, 0, 200); }</style>",
    )
    two = _xhtml("Twee", f'<h1>Hoofdstuk twee</h1>{FILL}<h2 id="midden">Midden</h2>{FILL}')
    three = _xhtml("Drie", "<h1>Hoofdstuk drie</h1><p>Einde.</p>")
    nav = _xhtml(
        "Inhoud",
        '<nav epub:type="toc"><ol>'
        '<li><a href="ch1.xhtml">Een</a></li><li><a href="ch2.xhtml">Twee</a></li>'
        '<li><a href="ch3.xhtml">Drie</a></li></ol></nav>',
    )
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">e2e-mort</dc:identifier>'
        "<dc:title>Mort</dc:title><dc:creator>Terry Pratchett</dc:creator><dc:language>nl</dc:language></metadata>"
        '<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="c3" href="ch3.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="css" href="style.css" media-type="text/css"/>'
        '<item id="img" href="img.png" media-type="image/png"/></manifest>'
        '<spine><itemref idref="c1"/><itemref idref="c2"/><itemref idref="c3"/></spine></package>'
    )
    container = (
        '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip")
        for name, data in [
            ("META-INF/container.xml", container),
            ("OEBPS/content.opf", opf),
            ("OEBPS/nav.xhtml", nav),
            ("OEBPS/ch1.xhtml", one),
            ("OEBPS/ch2.xhtml", two),
            ("OEBPS/ch3.xhtml", three),
            ("OEBPS/style.css", '@import url("extra.css");\n.rood { color: rgb(200, 0, 0); }'),
            ("OEBPS/extra.css", "body.boek h1 { letter-spacing: 3px; }"),
        ]:
            z.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
        z.writestr("OEBPS/img.png", PNG)
    return out.getvalue()


def _put(media: Any, account: Any, parent: str, name: str, data: bytes) -> str:
    r = media.server.call(
        account,
        "PUT",
        f"/api/v1/files/{parent}/upload",
        params={"name": name},
        content=data,
        headers={"Content-Length": str(len(data))},
        expect=201,
    )
    return r.json()["id"]


# Wat in het iframe staat, gelezen door de pagina zelf (dezelfde oorsprong)
IN_FRAME = """([selector, what]) => {
  const doc = document.querySelector("iframe.boeken-reader-frame")?.contentDocument;
  const el = doc?.querySelector(selector);
  if (!el) return null;
  if (what === "color") return doc.defaultView.getComputedStyle(el).color;
  if (what === "size") return doc.defaultView.getComputedStyle(el).fontSize;
  if (what === "spacing") return doc.defaultView.getComputedStyle(el).letterSpacing;
  if (what === "text") return el.textContent;
  return el.getAttribute(what);
}"""
COUNT = """(selector) => {
  const doc = document.querySelector("iframe.boeken-reader-frame")?.contentDocument;
  return doc ? doc.querySelectorAll(selector).length : -1;
}"""


def _frame(page: Any, selector: str, what: str = "text") -> Any:
    return page.evaluate(IN_FRAME, [selector, what])


def _wait_frame(page: Any, selector: str) -> None:
    page.wait_for_function(
        "(s) => !!document.querySelector('iframe.boeken-reader-frame')?.contentDocument?.querySelector(s)",
        arg=selector,
    )


def _mine(media: Any, account: Any, book: str) -> Any:
    return media.server.call(account, "GET", f"/api/v1/boeken/boeken/{book}", expect=200).json()["mine"]


def _until(check: Any, timeout: float = 10) -> Any:
    end = time.monotonic() + timeout
    while True:
        value = check()
        if value or time.monotonic() > end:
            return value
        time.sleep(0.2)


def test_een_epub_lezen(media: Any, media_browsers: Any) -> None:
    admin = media.admin
    root = media.folder(admin, "Lezen (e2e)")
    pratchett = media.folder(admin, "Terry Pratchett", root)
    mort = media.folder(admin, "Mort (1987)", pratchett)
    node = _put(media, admin, mort, "Mort.epub", epub())
    lib = media.server.call(
        admin,
        "POST",
        "/api/v1/media/libraries",
        json={"root_id": root, "kind": "books", "name": "Lezen (e2e)"},
        expect=201,
    ).json()
    media.server.call(admin, "POST", "/api/v1/boeken/scannen", params={"library": lib["id"]}, expect=200)
    books = media.server.call(admin, "GET", f"/api/v1/boeken/bibliotheek/{lib['id']}", expect=200)
    book = next(b["id"] for b in books.json()["books"] if b["title"] == "Mort")

    page = media_browsers.context_as(admin).new_page()
    csp: list[str] = []
    page.on("console", lambda m: csp.append(f"{m.text} @ {m.location}") if "Content Security Policy" in m.text else None)
    open_app(page)
    page.goto(f"/boeken/boek/{book}")
    expect(page.get_by_role("heading", name="Mort", level=1)).to_be_visible()
    mine = page.get_by_role("group", name="Hoe sta je met dit boek")
    expect(mine.get_by_label("Status")).to_have_value("")

    # Lezen: het eerste hoofdstuk, schoon
    page.locator(".boeken-read").get_by_role("link", name="Lezen").click()
    expect(page).to_have_url(re.compile(rf"/boeken/lezen/{book}\?bestand={node}$"))
    _wait_frame(page, "h1#begin")
    assert _frame(page, "h1") == "Hoofdstuk een"
    for bad in ["script", "form", "input", "iframe", "style", "link", "[onclick]"]:
        assert page.evaluate(COUNT, bad) == 0, bad
    assert page.title() != "GEHACKT"
    assert (_frame(page, "#img", "src") or _frame(page, "img", "src") or "").startswith("blob:")
    assert _frame(page, "#buiten", "data-epub-out") == "https://example.com/x"
    assert _frame(page, "#buiten", "href") == "#"
    assert _frame(page, "#js", "href") is None and _frame(page, "#js", "data-epub-out") is None
    # De CSS van het boek (ook via @import en <style>) en het style-attribuut, zonder CSP-fout
    assert _frame(page, ".rood", "color") == "rgb(200, 0, 0)"
    assert _frame(page, "#groen", "color") == "rgb(0, 128, 0)"
    assert _frame(page, "h1", "spacing") == "3px"
    assert csp == [], csp

    # Groter, en donker kleurt de tekst van het boek mee
    size = _frame(page, "p.rood", "size")
    page.get_by_role("button", name="Groter").click()
    page.wait_for_function(
        "(s) => getComputedStyle(document.querySelector('iframe.boeken-reader-frame').contentDocument.querySelector('p.rood')).fontSize !== s",
        arg=size,
    )
    page.get_by_label("Kleuren").select_option("dark")
    page.wait_for_function(
        "() => getComputedStyle(document.querySelector('iframe.boeken-reader-frame').contentDocument.querySelector('.rood')).color !== 'rgb(200, 0, 0)'"
    )

    # Een link naar een ander hoofdstuk (met anker): de lezer gaat erheen en bewaart de plek
    page.frame_locator("iframe.boeken-reader-frame").locator("#naar2").click()
    _wait_frame(page, "h2#midden")
    expect(page.get_by_label("Inhoud")).to_have_value("1")
    place = _until(lambda: (_mine(media, admin, book) or {}).get("place"))
    assert place and place["node"] == node and place["chapter"] == 1 and place["fraction"] > 0.2
    assert _mine(media, admin, book)["status"] == "reading"

    # Herladen: verder waar je was
    page.reload()
    _wait_frame(page, "h2#midden")
    assert _frame(page, "h1") == "Hoofdstuk twee"
    expect(page.get_by_label("Inhoud")).to_have_value("1")

    # Het laatste hoofdstuk: uit, en dan Gelezen
    page.get_by_role("button", name="Volgende hoofdstuk").click()
    _wait_frame(page, "p")
    expect(page.get_by_text("Uit! Klaar met dit boek?")).to_be_visible()
    page.get_by_role("button", name="Gelezen", exact=True).click()
    expect(page.locator(".toast-message", has_text="Bewaard.")).to_be_visible()
    assert _until(lambda: _mine(media, admin, book)["status"] == "read")
    assert csp == [], csp

    # Mijn boeken: het boek staat bij Gelezen
    page.goto("/boeken/mijn")
    expect(page.get_by_role("tab", name=re.compile("^Gelezen"))).to_be_visible()
    expect(page.locator(".boeken-mine-card")).to_contain_text("Mort")
    expect(page.locator(".boeken-mine-card")).to_contain_text("Gelezen op")

    # De pagina van het boek: sterren, en de status blijft
    page.locator(".boeken-mine-card").get_by_role("link", name="Mort").click()
    mine = page.get_by_role("group", name="Hoe sta je met dit boek")
    expect(mine.get_by_label("Status")).to_have_value("read")
    mine.get_by_label("Sterren").select_option("4")
    assert _until(lambda: _mine(media, admin, book)["stars"] == 4)
    assert _mine(media, admin, book)["status"] == "read"
