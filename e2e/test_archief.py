"""Archieven in Bestanden: "Uitpakken naar…" met de mappenkiezer (via rechtsklik) en "Inpakken
als…" met een eigen naam, waarvan de extensie het formaat kiest (api/app/routers/archive_tools.py,
web/src/browser/actions.ts)."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Page, expect

from conftest import Account, Server, create_user
from seed_browser import children, mkdir, upload

ROWS = "#inhoud [role=row][aria-rowindex]"


def row(page: Page, name: str) -> Any:
    return page.locator(ROWS).filter(has=page.get_by_text(name, exact=True))


def a_zip(items: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in items.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_uitpakken_naar_en_inpakken_als(
    server: Server, admin: Account, context_as: Callable[..., Any]
) -> None:
    me = create_user(server, admin)
    home = server.call(me, "GET", "/api/v1/files/root", expect=200).json()["folder"]["id"]
    doel = mkdir(server, me, home, "Doel")
    upload(
        server, me, home, "reis.zip", a_zip({"Reis/dag 1.txt": b"strand", "Reis/dag 2.txt": b"x"})
    )

    page = context_as(me).new_page()
    page.goto(f"/map/{home}")
    target = row(page, "reis.zip")
    target.locator(".cell-date").click(button="right")
    menu = page.get_by_role("menu", name="Acties voor reis.zip")
    menu.get_by_role("menuitem", name="Uitpakken naar…", exact=True).click()

    picker = page.get_by_role("dialog", name="reis.zip uitpakken naar")
    picker.get_by_text("Doel", exact=True).dblclick()
    picker.get_by_role("button", name="Hier uitpakken", exact=True).click()
    # Eén map bovenaan in het archief: die komt rechtstreeks in Doel
    expect(page.locator(".toast-message", has_text="Uitgepakt in Doel: Reis")).to_be_visible()
    assert children(server, me, doel) == ["Reis"]

    # Inpakken als 7z: de naam kiest het formaat
    target.locator(".cell-date").click(button="right")
    menu.get_by_role("menuitem", name="Inpakken als…", exact=True).click()
    dialog = page.get_by_role("dialog", name="reis.zip inpakken")
    field = dialog.get_by_role("textbox")
    expect(field).to_have_value("reis.zip")
    field.fill("reis.rar")
    dialog.get_by_role("button", name="Inpakken", exact=True).click()
    expect(
        dialog.get_by_text("Laat de naam eindigen op .zip, .7z, .tar of .tar.gz")
    ).to_be_visible()
    # Opnieuw in het veld: de focus selecteert alleen de naam (selectBaseName), dus eerst alles
    field.press("Control+a")
    field.press_sequentially("reis.7z")
    dialog.get_by_role("button", name="Inpakken", exact=True).click()
    expect(page.locator(".toast-message", has_text="Ingepakt als reis.7z")).to_be_visible()
    assert "reis.7z" in children(server, me, home)
