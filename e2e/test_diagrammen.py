"""Diagrammen (plugin diagrammen, docs/diagrammen.md): in Studio vormen neerzetten, verbinden,
tekst typen, bewaren in Bestanden en weer openen; een draw.io-bestand uit Bestanden inlezen."""

from __future__ import annotations

import json
import re

from playwright.sync_api import expect

DRAWIO = """<mxfile><diagram name="Netwerk"><mxGraphModel><root>
<mxCell id="0"/><mxCell id="1" parent="0"/>
<mxCell id="a" value="Router" style="rounded=1;fillColor=#dae8fc;" vertex="1" parent="1">
  <mxGeometry x="40" y="40" width="120" height="60" as="geometry"/></mxCell>
<mxCell id="b" value="NAS" style="shape=cylinder3;" vertex="1" parent="1">
  <mxGeometry x="300" y="40" width="80" height="90" as="geometry"/></mxCell>
<mxCell id="e" value="1 Gbit" style="edgeStyle=orthogonalEdgeStyle;" edge="1" parent="1"
  source="a" target="b"><mxGeometry relative="1" as="geometry"/></mxCell>
</root></mxGraphModel></diagram></mxfile>"""


def test_tekenen_verbinden_bewaren_en_openen(context_as, user_factory, server):
    user = user_factory(name="Diagram Teken")
    page = context_as(user).new_page()
    page.set_viewport_size({"width": 1400, "height": 900})
    page.goto("/studio")
    page.get_by_role("link", name=re.compile("^Diagrammen")).click()
    expect(page).to_have_url(re.compile("/studio/diagram-edit$"))
    canvas = page.locator(".dg-svg")
    expect(canvas).to_be_visible()
    box = canvas.bounding_box()
    assert box
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

    # Een rechthoek (komt in het midden) naar linksboven slepen, dan een ruit in het midden
    page.get_by_role("button", name="Rechthoek").click()
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx - 150, cy - 150, steps=5)
    page.mouse.up()
    page.get_by_role("button", name="Beslissing").click()
    expect(page.locator("[data-shape]")).to_have_count(2)

    # Verbinden: van het onderste punt van de rechthoek naar de ruit slepen
    page.mouse.click(box["x"] + 10, box["y"] + 10)
    page.mouse.move(cx - 150, cy - 150, steps=3)
    ports = page.locator("[data-port]")
    expect(ports).to_have_count(4)
    port = ports.nth(2).bounding_box()
    assert port
    page.mouse.move(port["x"] + port["width"] / 2, port["y"] + port["height"] / 2)
    page.mouse.down()
    page.mouse.move(cx, cy, steps=8)
    page.mouse.up()
    expect(page.locator("[data-link]")).to_have_count(1)

    # Tekst: dubbelklik op de ruit
    page.mouse.dblclick(cx, cy)
    page.keyboard.type("Klaar?")
    page.mouse.click(box["x"] + 10, box["y"] + box["height"] - 10)
    expect(canvas.locator("text", has_text="Klaar?")).to_have_count(1)

    # Ongedaan maken en opnieuw
    page.keyboard.press("Control+z")
    expect(canvas.locator("text", has_text="Klaar?")).to_have_count(0)
    page.keyboard.press("Control+y")
    expect(canvas.locator("text", has_text="Klaar?")).to_have_count(1)

    # Bewaren in Bestanden (de thuismap) als "stroom.diagram"
    page.get_by_role("button", name=re.compile(r"^Opslaan( •)?$")).click()
    page.get_by_role("dialog").get_by_role("button", name="Hier bewaren").click()
    name = page.get_by_role("dialog").get_by_label("Bestandsnaam")
    name.fill("stroom")
    page.get_by_role("dialog").get_by_role("button", name="Opslaan").click()
    toasts = page.get_by_role("region", name="Meldingen")
    expect(toasts.get_by_text("Bewaard in Bestanden: stroom.diagram")).to_be_visible()

    children = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["children"]
    made = next(n for n in children if n["name"] == "stroom.diagram")
    data = json.loads(
        server.call(user, "GET", f"/api/v1/files/{made['id']}/content", expect=200).content
    )
    assert data["format"] == "platform-diagram"
    [first] = data["pages"]
    assert {s["type"] for s in first["shapes"]} == {"rect", "diamond"}
    assert len(first["links"]) == 1
    assert "Klaar?" in {s["text"] for s in first["shapes"]}

    # Weer openen zoals "Bewerken in Diagrammen" in Bestanden (een verse pagina, zonder concept)
    page.evaluate("localStorage.removeItem('diagrammen.concept')")
    page.goto(f"/tools/diagram-edit?ids={made['id']}")
    expect(page.locator("[data-shape]")).to_have_count(2)
    expect(page.locator("[data-link]")).to_have_count(1)
    expect(page.locator(".dg-svg text", has_text="Klaar?")).to_have_count(1)


def test_drawio_uit_bestanden(context_as, user_factory, server):
    user = user_factory(name="Diagram Drawio")
    home = server.call(user, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    r = server.call(
        user,
        "PUT",
        f"/api/v1/files/{home}/upload",
        params={"name": "netwerk.drawio"},
        content=DRAWIO.encode(),
    )
    assert r.status_code == 201, r.text
    page = context_as(user).new_page()
    page.goto(f"/tools/diagram-edit?ids={r.json()['id']}")
    expect(page.locator("[data-shape]")).to_have_count(2)
    expect(page.locator("[data-link]")).to_have_count(1)
    svg = page.locator(".dg-svg")
    for text in ("Router", "NAS", "1 Gbit"):
        expect(svg.locator("text", has_text=text)).to_have_count(1)
    expect(page.get_by_role("tab", name="Netwerk")).to_be_visible()
