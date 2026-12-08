"""Muziek → YouTube (Jonas 8-12): de kanaalnaam bij een video is aanklikbaar zoals op YouTube en
opent de kanaalpagina met albums en afspeellijsten; elke lijst gaat met één knop in zijn geheel
naar de gekozen map, meerdere tegelijk kan ook. Een kanaal zonder id zoekt de pagina op zijn naam,
en een geplakte link naar een afspeellijst opent die ene lijst. YouTube zelf is vanuit de
sandbox onbereikbaar: de routes onder /api/v1/youtube vangt de test af (page.route); wat de
server met POST /artiesten/download doet, test api/tests/test_youtube_artiesten.py."""

from __future__ import annotations

import base64
import json
import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

from media_harness import open_app

UC = "UC" + "n" * 22
GANG = "UC" + "g" * 22
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
RESULTS = [
    {"id": "aaaaaaaaaaa", "title": "Night Lovell - Dark Light", "channel": "Night Lovell",
     "channel_id": UC, "duration": 218, "live": False},
    {"id": "bbbbbbbbbbb", "title": "Night Lovell - Deira City Centre", "channel": "GANGSTER GANG",
     "channel_id": None, "duration": 211, "live": False},
]  # fmt: skip
ALBUM = "OLAK5uy_" + "a" * 33
LISTS = [
    {"id": ALBUM, "title": "Red Teenage Melody", "kind": "album", "count": 12,
     "thumb": "https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg"},
    {"id": "PL" + "b" * 32, "title": "Beste nummers", "kind": "playlist", "count": 30,
     "thumb": None},
    {"id": "PL" + "c" * 32, "title": "Live", "kind": "playlist", "count": None, "thumb": None},
]  # fmt: skip
MIX = "PL" + "d" * 32


def test_kanaal_aanklikken_en_hele_lijst_downloaden(media: Any, media_browsers: Any) -> None:
    admin = media.admin
    root = media.folder(admin, "Muziek (YouTube-kanalen)")
    media.server.call(admin, "POST", "/api/v1/media/libraries", json={"root_id": root,
                      "kind": "music", "name": "Muziek (YouTube-kanalen)"}, expect=201)  # fmt: skip
    context = media_browsers.context_as(admin)
    page = context.new_page()
    open_app(page)
    asked: list[str] = []
    posted: list[dict] = []

    def youtube(route: Any) -> None:
        request = route.request
        url = urlsplit(request.url)
        path = url.path.removeprefix("/api/v1/youtube")
        query = parse_qs(url.query)
        asked.append(f"{request.method} {path} {query}")
        if path == "":
            route.fulfill(json={"enabled": True})
        elif path == "/mp3":
            route.fulfill(json=[])
        elif path == "/zoek":
            route.fulfill(json=RESULTS)
        elif path == "/artiesten":
            fans = {"id": "UC" + "h" * 22, "title": "Gangster Gang Fans", "handle": None}
            route.fulfill(json=[{"id": GANG, "title": "GANGSTER GANG", "handle": "@gang"}, fans])
        elif re.fullmatch(r"/artiesten/UC[A-Za-z0-9_-]{22}/lijsten", path):
            route.fulfill(json=LISTS)
        elif path == "/lijst":
            assert query["u"] == [f"https://www.youtube.com/playlist?list={MIX}"]
            route.fulfill(json={"id": MIX, "title": "Mijn mix", "channel": "Night Lovell",
                                "channel_id": UC, "thumb": None, "count": 7})  # fmt: skip
        elif path == "/artiesten/download" and request.method == "POST":
            body = json.loads(request.post_data or "{}")
            posted.append(body)
            route.fulfill(status=202, json={"folder": body["folder"], "lists": len(body["lists"])})
        else:
            route.fulfill(status=404, json={"detail": {"code": "nep", "message": path}})

    page.route(re.compile(r".*/api/v1/youtube(?:[/?].*)?$"), youtube)
    page.route("https://i.ytimg.com/**", lambda r: r.fulfill(body=PNG, content_type="image/png"))
    page.goto("/muziek?tab=youtube")
    search = page.get_by_label("Zoeken op YouTube")
    search.fill("night lovell")
    search.press("Enter")
    results = page.get_by_role("list", name="Resultaten van YouTube")
    expect(results).to_contain_text("Night Lovell - Dark Light")

    # De kanaalnaam is aanklikbaar: de kanaalpagina met albums en afspeellijsten
    results.get_by_role("button", name="Night Lovell", exact=True).click()
    expect(page.get_by_role("heading", name="Night Lovell", level=2)).to_be_visible()
    expect(page.get_by_role("heading", name="Albums", level=3)).to_be_visible()
    expect(page.get_by_role("heading", name="Afspeellijsten", level=3)).to_be_visible()
    assert any(a.startswith(f"GET /artiesten/{UC}/lijsten") for a in asked), asked

    # Eén album met één knop, in zijn geheel
    page.get_by_role("button", name="Red Teenage Melody downloaden").click()
    expect(page.get_by_role("button", name="Klaargezet")).to_have_count(1)
    first = posted[-1]
    assert first["artist"] == "Night Lovell" and first["kind"] == "mp3" and first["folder"]
    assert first["lists"] == [{"id": ALBUM, "title": "Red Teenage Melody"}]

    # Meerdere tegelijk
    page.get_by_role("checkbox", name="Beste nummers kiezen").check()
    page.get_by_role("checkbox", name="Live kiezen").check()
    page.get_by_role("button", name=re.compile(r"^2 lijsten downloaden naar ")).click()
    expect(page.get_by_role("button", name="Klaargezet")).to_have_count(3)
    assert [x["title"] for x in posted[-1]["lists"]] == ["Beste nummers", "Live"]

    # Terug naar de zoekresultaten; een kanaal zonder id zoekt de pagina op zijn naam
    page.get_by_role("button", name="Terug").click()
    expect(results).to_be_visible()
    results.get_by_role("button", name="GANGSTER GANG", exact=True).click()
    expect(page.get_by_role("heading", name="GANGSTER GANG", level=2)).to_be_visible()
    expect(page.get_by_role("heading", name="Albums", level=3)).to_be_visible()
    assert any(a.startswith("GET /artiesten {'q': ['GANGSTER GANG']}") for a in asked), asked
    assert any(a.startswith(f"GET /artiesten/{GANG}/lijsten") for a in asked), asked

    # Een geplakte link naar een afspeellijst: die ene lijst, met één knop
    page.get_by_role("button", name="Terug").click()
    search.fill(f"https://www.youtube.com/playlist?list={MIX}")
    search.press("Enter")
    expect(page.get_by_role("heading", name="Night Lovell", level=2)).to_be_visible()
    page.get_by_role("button", name="Mijn mix downloaden").click()
    expect(page.get_by_role("button", name="Klaargezet")).to_have_count(1)
    assert posted[-1]["lists"] == [{"id": MIX, "title": "Mijn mix"}]
    assert posted[-1]["artist"] == "Night Lovell"
    # en van daar het hele kanaal
    page.get_by_role("button", name="Alle albums en afspeellijsten van Night Lovell").click()
    expect(page.get_by_role("heading", name="Albums", level=3)).to_be_visible()
    assert not any(a.startswith("GET /zoek {'q': ['https://") for a in asked), asked
