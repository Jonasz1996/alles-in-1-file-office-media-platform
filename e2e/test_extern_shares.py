"""Externe opslag: Shares ophalen in het formulier, en de SMB-foutcode met een tip (bugfixronde 1
van 8/12, punt 5. Jonas: "root map truenas smb word nog geweigerd"; zoals Dolphin met
smb://gebruiker@server/). Tegen een echte Samba met alleen SMB 3.1.1 en versleuteling verplicht
(zoals TrueNAS met minimum protocol SMB3). Alleen als smbd er is en we root zijn (de sandbox).

1. Een fout wachtwoord: de melding, de SMB-code met de stap (inloggen) en de TrueNAS-tip.
2. Het goede wachtwoord: Shares ophalen geeft de shares (zonder verborgen geheim$), kies er een,
   opslaan en bladeren.
3. Een bewaarde verbinding met een share die niet bestaat: de fout met code en tip op de pagina,
   Bewerken, Shares ophalen met het bewaarde wachtwoord, kiezen, opslaan: de map laadt.
"""

from __future__ import annotations

import os
import re
import shutil

import pytest
from playwright.sync_api import expect
from tests.test_extern_samba import start_samba, stop_samba

pytestmark = pytest.mark.skipif(not shutil.which("smbd") or os.geteuid() != 0, reason="geen smbd")


@pytest.mark.media
def test_shares_ophalen_en_de_smb_foutcode(media, media_browsers, tmp_path):
    port, proc, share = start_samba(tmp_path, "SMB3_11", "SMB3_11", "required")
    try:
        user = media.user()
        page = media_browsers.context_as(user).new_page()
        page.goto("/extern")

        # --- 1. fout wachtwoord ---
        page.get_by_role("button", name="Verbinding toevoegen").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Server (naam of IP-adres)", exact=True).fill("127.0.0.1")
        dialog.get_by_label("Poort", exact=True).fill(str(port))
        dialog.get_by_label("Gebruikersnaam", exact=True).fill("exttest")
        dialog.get_by_label("Wachtwoord", exact=True).fill("fout")
        dialog.get_by_role("button", name="Shares ophalen").click()
        error = dialog.locator("[data-extern=error]")
        expect(error).to_contain_text("De server weigert de login")
        expect(error.locator("[data-extern=detail]")).to_have_text(
            "SMB-code STATUS_LOGON_FAILURE, bij inloggen"
        )
        expect(error.locator("[data-extern=tip]")).to_contain_text("Tip voor TrueNAS")
        error.screenshot(path=str(media.server.data_dir.parent / "extern-fout.png"))

        # --- 2. shares ophalen en kiezen ---
        dialog.get_by_label("Wachtwoord", exact=True).fill("geheim")
        dialog.get_by_role("button", name="Shares ophalen").click()
        pick = dialog.get_by_role("group", name="Kies een share")
        expect(pick.get_by_role("button")).to_have_text(["Hele server", "data", "media"])
        expect(error).to_be_hidden()
        pick.get_by_role("button", name="media").click()
        expect(dialog.get_by_label("Share", exact=True)).to_have_value("media")
        expect(pick.get_by_role("button", name="media")).to_have_attribute("aria-pressed", "true")
        dialog.screenshot(path=str(media.server.data_dir.parent / "extern-shares.png"))
        dialog.get_by_role("button", name="Opslaan", exact=True).click()
        expect(page).to_have_url(re.compile(r"/extern/[\w-]+$"))
        expect(page.get_by_text("Deze map is leeg")).to_be_visible()

        # --- 3. een share die niet bestaat: fout, bewerken, kiezen ---
        conn = media.server.call(
            user, "POST", "/api/v1/extern/connections?test=false",
            json={"name": "NAS", "kind": "smb", "host": "127.0.0.1", "port": port,
                  "share": "fout", "username": "exttest", "password": "geheim"},
            expect=201,
        ).json()  # fmt: skip
        page.goto(f"/extern/{conn['id']}")
        error = page.locator("[data-extern=error]")
        expect(error).to_contain_text("Deze share bestaat niet op de server")
        expect(error.locator("[data-extern=detail]")).to_have_text(
            "SMB-code STATUS_BAD_NETWORK_NAME, bij share openen"
        )
        expect(error.locator("[data-extern=tip]")).to_contain_text("Shares ophalen")
        page.get_by_role("button", name="Bewerken").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_role("button", name="Shares ophalen").click()  # bewaard wachtwoord
        dialog.get_by_role("group", name="Kies een share").get_by_role(
            "button", name="data"
        ).click()
        dialog.get_by_role("button", name="Opslaan", exact=True).click()
        expect(dialog).to_be_hidden()
        expect(page.locator("[data-extern=error]")).to_be_hidden()
        expect(page.get_by_text("Deze map is leeg")).to_be_visible()
    finally:
        stop_samba(proc, share)
