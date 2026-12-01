"""Passkeys in de browser (BACKLOG punten 8 en 19): toevoegen op Account, uitloggen, inloggen
met de passkey en weghalen, met de virtuele sleutel van Chromium (CDP WebAuthn). De pagina
draait op http://localhost: WebAuthn staat alleen https of localhost toe (een IP-adres zoals
127.0.0.1 kan geen RP-ID zijn), en de server rekent rp_id uit de hostnaam."""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.p6


def test_passkey_toevoegen_inloggen_en_weghalen(browsers, server, user_factory):
    user = user_factory("user", name="Paskia")
    base = f"http://localhost:{server.port}"
    context = browsers.new_context(base_url=base)
    r = context.request.post(
        f"{base}/api/v1/auth/login", data={"email": user.email, "password": user.password}
    )
    assert r.ok, r.text()
    page = context.new_page()
    cdp = context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    cdp.send(
        "WebAuthn.addVirtualAuthenticator",
        {
            "options": {
                "protocol": "ctap2",
                "transport": "internal",
                "hasResidentKey": True,
                "hasUserVerification": True,
                "isUserVerified": True,
                "automaticPresenceSimulation": True,
            }
        },
    )

    # Toevoegen op Account
    page.goto("/account")
    block = page.get_by_role("region", name="Passkeys", exact=True)
    expect(block).to_be_visible()
    expect(block.get_by_text("Nog geen passkeys.")).to_be_visible()
    block.get_by_label("Naam (bijv. Telefoon of Laptop)", exact=True).fill("Laptop")
    block.get_by_role("button", name="Passkey toevoegen", exact=True).click()
    toasts = page.get_by_role("region", name="Meldingen", exact=True)
    expect(toasts.get_by_text("Passkey “Laptop” toegevoegd")).to_be_visible()
    expect(block.get_by_text("Laptop", exact=True)).to_be_visible()

    # Uitloggen (alle cookies weg) en inloggen met de passkey, zonder naam of wachtwoord
    context.clear_cookies()
    page.goto("/")
    knop = page.get_by_role("button", name="Inloggen met een passkey", exact=True)
    expect(knop).to_be_visible()
    knop.click()
    expect(page.get_by_role("heading", name="Bestanden", exact=True)).to_be_visible()
    me = page.evaluate("async () => (await fetch('/api/v1/auth/refresh', {method: 'POST'})).status")
    assert me == 200

    # Weghalen: daarna staat er geen passkey meer
    page.goto("/account")
    block = page.get_by_role("region", name="Passkeys", exact=True)
    expect(block.get_by_text("Laptop", exact=True)).to_be_visible()
    block.get_by_role("button", name="Passkey Laptop weghalen", exact=True).click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Weghalen", exact=True).click()
    expect(block.get_by_text("Nog geen passkeys.")).to_be_visible()
    assert browsers.close(context) == []
