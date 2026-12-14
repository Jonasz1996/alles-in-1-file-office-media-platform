"""Gesprekken in de browser (plugin gesprekken): een gesprek beginnen, een bericht live zien
binnenkomen, de vinkjes (gelezen), een bestand van het toestel delen, en een video-oproep met
WebRTC tussen twee browsers (nep-camera van Chromium). De API-tests staan in
api/tests/test_gesprekken.py."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import expect

from conftest import Server, chromium_path, menu_link

pytestmark = pytest.mark.p6


@pytest.fixture
def browser(pw: Any) -> Iterator[Any]:
    """Chromium met een nep-camera en -microfoon, zonder vraag om toestemming."""
    from playwright.sync_api import expect as e

    e.set_options(timeout=15_000)
    b = pw.chromium.launch(
        executable_path=chromium_path(),
        args=[
            "--no-proxy-server",
            "--use-fake-device-for-media-stream",
            "--use-fake-ui-for-media-stream",
            "--autoplay-policy=no-user-gesture-required",
        ],
        headless=os.environ.get("E2E_HEADED") != "1",
    )
    try:
        yield b
    finally:
        b.close()


def test_chatten_en_videobellen(browsers, server: Server, user_factory) -> None:
    ann = user_factory(name="Ann Chat")
    bob = user_factory(name="Bob Chat")
    a = browsers.context_as(ann, permissions=["camera", "microphone"]).new_page()
    b = browsers.context_as(bob, permissions=["camera", "microphone"]).new_page()

    a.goto("/")
    menu_link(a, "Gesprekken").click()
    expect(a.get_by_role("heading", name="Gesprekken", exact=True)).to_be_visible()
    a.get_by_role("button", name="Nieuw gesprek", exact=True).click()
    a.get_by_label("Zoek mensen (naam of e-mailadres)").fill("Bob")
    a.get_by_role("button", name="Bob Chat").click()
    a.get_by_role("button", name="Beginnen", exact=True).click()
    expect(a.get_by_role("heading", name="Bob Chat", exact=True, level=2)).to_be_visible()

    b.goto("/gesprekken")
    expect(b.get_by_role("heading", name="Gesprekken", exact=True)).to_be_visible()

    # Ann stuurt; Bob ziet het gesprek met 1 ongelezen
    a.get_by_label("Typ een bericht").fill("Hallo Bob!")
    a.get_by_label("Typ een bericht").press("Enter")
    expect(a.locator(".chat-msg.mine").filter(has_text="Hallo Bob!")).to_be_visible()
    expect(b.get_by_label("1 ongelezen")).to_be_visible()
    b.get_by_role("button", name="Ann Chat").click()
    expect(b.locator(".chat-msg").filter(has_text="Hallo Bob!")).to_be_visible()
    # Gelezen: Ann ziet blauwe vinkjes
    expect(a.locator(".chat-ticks.read")).to_have_count(1)

    # Bob antwoordt live
    b.get_by_label("Typ een bericht").fill("Hoi Ann")
    b.get_by_role("button", name="Versturen", exact=True).click()
    expect(a.locator(".chat-msg").filter(has_text="Hoi Ann")).to_be_visible()

    # Een bestand van het toestel delen: Bob kan het openen
    a.get_by_role("button", name="Bestand delen", exact=True).click()
    a.get_by_role("menuitem", name="Van dit toestel").click()
    a.locator(".chat-attach input[type=file]").set_input_files(
        [{"name": "notitie.txt", "mimeType": "text/plain", "buffer": b"boodschappen"}]
    )
    expect(b.locator(".chat-file").filter(has_text="notitie.txt")).to_be_visible()
    expect(b.locator(".chat-file").get_by_role("button", name="Openen")).to_be_visible()

    # Video-oproep: Ann belt, Bob neemt op, beiden zien een verbonden tegel
    a.get_by_role("button", name="Videobellen", exact=True).click()
    expect(b.get_by_role("alertdialog", name="Inkomende oproep")).to_be_visible()
    b.get_by_role("button", name="Opnemen", exact=True).click()
    for page in (a, b):
        call = page.get_by_role("region", name="Oproep")
        expect(call).to_be_visible()
        expect(call.locator(".call-tile")).to_have_count(2)
    # De video van de ander speelt echt (WebRTC verbonden)
    a.wait_for_function(
        "() => [...document.querySelectorAll('.call-tile video')].some("
        "v => !v.muted && v.srcObject && v.videoWidth > 0)",
        timeout=20_000,
    )
    b.get_by_role("button", name="Microfoon uit", exact=True).click()
    expect(b.get_by_role("button", name="Microfoon aan", exact=True)).to_be_visible()
    a.get_by_role("button", name="Ophangen", exact=True).click()
    expect(b.get_by_role("region", name="Oproep")).to_have_count(0)
    expect(a.locator(".chat-line.call").first).to_contain_text("Video-oproep")
