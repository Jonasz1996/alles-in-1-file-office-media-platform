"""OPNsense in de browser (plugin opnsense, docs/opnsense.md): tegen een nagemaakte OPNsense (de
API met sleutel en geheim, in dit proces): via het menu naar de pagina, de verbinding testen, een
back-up nemen, een versleutelde export inlezen, vergelijken, downloaden en een versie terugzetten
via de API. De API-tests (ook het volledig terugzetten via de webinterface) staan in
api/tests/test_opnsense.py."""

from __future__ import annotations

import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect

from conftest import menu_link

KEY, SECRET = "e2e-sleutel", "e2e-geheim"


def cfg(host: str, when: str) -> bytes:
    return (
        '<?xml version="1.0"?>\n<opnsense>\n  <system>\n'
        f"    <hostname>{host}</hostname>\n    <domain>thuis.lan</domain>\n"
        f"  </system>\n  <revision>\n    <username>root@10.0.0.2</username>\n"
        f"    <time>{when}</time>\n    <description>Firewall: Rules saved</description>\n"
        "  </revision>\n</opnsense>\n"
    ).encode()


def encrypt(xml: bytes, password: str) -> bytes:
    """Zoals OPNsense een export versleutelt (openssl enc -aes-256-cbc -md sha512 -pbkdf2)."""
    import hashlib
    import os

    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    salt = os.urandom(8)
    m = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, 100_000, 48)
    pad = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(m[:32]), modes.CBC(m[32:])).encryptor()
    ct = enc.update(pad.update(xml) + pad.finalize()) + enc.finalize()
    body = base64.encodebytes(b"Salted__" + salt + ct).decode()
    return (
        "---- BEGIN config.xml ----\nVersion: OPNsense 25.7\nCipher: AES-256-CBC\n"
        f"PBKDF2: 100000\nHash: SHA512\n\n{body}---- END config.xml ----\n"
    ).encode()


class Fake:
    def __init__(self) -> None:
        self.history = [cfg("fw", "1765100000.25")]
        self.reverted: list[str] = []
        self.rebooted = 0

    @staticmethod
    def time_of(data: bytes) -> str:
        return re.search(rb"<time>([^<]+)</time>", data).group(1).decode()


def serve(fake: Fake) -> ThreadingHTTPServer:
    want = "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # stil
            pass

        def send(self, status: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def answer(self) -> None:
            if self.headers.get("Authorization") != want:
                return self.send(401, b'{"status":401}')
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            path = self.path
            if path == "/api/core/backup/providers":
                return self.send(200, b'{"items":{"this":{"description":"This Firewall"}}}')
            if path == "/api/core/backup/download/this":
                return self.send(200, fake.history[-1], "application/octet-stream")
            if path == "/api/core/backup/backups/this":
                items = [
                    {"id": f"config-{fake.time_of(d)}.xml", "time": fake.time_of(d)}
                    for d in reversed(fake.history)
                ]
                return self.send(200, json.dumps({"items": items}).encode())
            if path.startswith("/api/core/backup/revert_backup/") and self.command == "POST":
                fake.reverted.append(path.rsplit("/", 1)[1])
                return self.send(200, b'{"status":"reverted"}')
            if path == "/api/core/system/reboot" and self.command == "POST":
                fake.rebooted += 1
                return self.send(200, b'{"status":"ok"}')
            return self.send(404, b'{"errorMessage":"Endpoint not found"}')

        do_GET = answer
        do_POST = answer

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def toast(page, text):
    """Een melding (niet de kopie voor schermlezers)."""
    return page.get_by_role("region", name="Meldingen").get_by_text(text)


def options(server, admin, **values) -> None:
    server.call(
        admin, "PUT", "/api/v1/admin/plugins/opnsense/options", json={"values": values}, expect=200
    )


def test_back_up_inlezen_vergelijken_en_terugzetten(context_as, admin, server, tmp_path):
    fake = Fake()
    httpd = serve(fake)
    shots = Path(tmp_path)
    try:
        options(
            server,
            admin,
            url=f"http://127.0.0.1:{httpd.server_address[1]}",
            api_key=KEY,
            api_secret=SECRET,
            interval_hours=0,
        )
        page = context_as(admin).new_page()
        page.goto("/")
        menu_link(page, "OPNsense").click()
        expect(page).to_have_url(re.compile(r"/opnsense$"))
        expect(page.get_by_role("heading", name="Verbinding")).to_be_visible()
        expect(page.get_by_text("alleen met de hand")).to_be_visible()

        page.get_by_role("button", name="Verbinding testen").click()
        expect(toast(page, "De verbinding met OPNsense werkt")).to_be_visible()

        page.get_by_role("button", name="Nu back-up nemen").click()
        expect(toast(page, "Nieuwe versie bewaard")).to_be_visible()
        items = page.locator(".opn-item")
        expect(items).to_have_count(1)
        expect(items.first).to_contain_text("Met de hand")
        expect(items.first).to_contain_text("fw.thuis.lan")
        expect(items.first).to_contain_text("Firewall: Rules saved")

        fake.history.append(cfg("fw2", "1765200000.5"))
        page.get_by_role("button", name="Nu back-up nemen").click()
        expect(items).to_have_count(2)

        # Een versleutelde export van een oude doos inlezen
        page.get_by_role("button", name="Export inlezen…").click()
        dialog = page.get_by_role("dialog", name="Export inlezen")
        export = tmp_path / "config-oud.xml"
        export.write_bytes(encrypt(cfg("oud", "1700000000"), "Geheim!1"))
        dialog.get_by_label("Van je computer…").set_input_files(export)
        expect(dialog.get_by_text("Gekozen: config-oud.xml")).to_be_visible()
        dialog.get_by_label("Wachtwoord van het bestand").fill("fout")
        dialog.get_by_role("button", name="Inlezen").click()
        expect(dialog.get_by_role("alert")).to_contain_text("Verkeerd wachtwoord")
        dialog.get_by_label("Wachtwoord van het bestand").fill("Geheim!1")
        dialog.get_by_role("button", name="Inlezen").click()
        expect(toast(page, "Ingelezen als nieuwe versie")).to_be_visible()
        expect(items).to_have_count(3)
        expect(items.first).to_contain_text("Ingelezen")
        page.screenshot(path=str(shots / "opnsense.png"), full_page=True)

        # Vergelijken: de tweede back-up (fw2) tegenover de eerste (fw)
        items.nth(1).get_by_role("button", name=re.compile("^Meer acties")).click()
        page.get_by_role("menuitem", name="Vergelijken met de vorige").click()
        diff = page.get_by_role("dialog", name="Wat er veranderde")
        expect(diff.locator(".opn-line.add")).to_contain_text(["+    <hostname>fw2</hostname>"])
        expect(diff.locator(".opn-line.del").first).to_contain_text("<hostname>fw</hostname>")
        expect(diff).to_contain_text("2 regels erbij")
        diff.screenshot(path=str(shots / "opnsense-diff.png"))
        diff.get_by_role("button", name="Sluiten", exact=True).click()

        # Downloaden: precies wat OPNsense gaf
        with page.expect_download() as got:
            items.nth(2).get_by_role("button", name="Downloaden").click()
        assert got.value.suggested_filename.startswith("config-fw.thuis.lan-")
        assert Path(got.value.path()).read_bytes() == cfg("fw", "1765100000.25")

        # Terugzetten via de API (OPNsense heeft de versie nog) en daarna herstarten
        items.nth(2).get_by_role("button", name=re.compile("^Meer acties")).click()
        page.get_by_role("menuitem", name="Terugzetten…").click()
        restore = page.get_by_role("dialog", name="Versie terugzetten")
        expect(restore.get_by_label(re.compile("Via de API"))).to_be_checked()
        expect(restore.get_by_label("Daarna herstarten (aangeraden)")).to_be_checked()
        restore.screenshot(path=str(shots / "opnsense-terugzetten.png"))
        restore.get_by_role("button", name="Terugzetten").click()
        expect(toast(page, re.compile("Teruggezet: Teruggezet in OPNsense"))).to_be_visible()
        assert fake.reverted == ["config-1765100000.25.xml"] and fake.rebooted == 1

        # De ingelezen versie staat niet in OPNsense: alleen volledig, met login
        items.first.get_by_role("button", name=re.compile("^Meer acties")).click()
        page.get_by_role("menuitem", name="Terugzetten…").click()
        restore = page.get_by_role("dialog", name="Versie terugzetten")
        expect(restore.get_by_label(re.compile("Via de API"))).to_be_disabled()
        expect(restore.get_by_label(re.compile("Volledig, met gebruikersnaam"))).to_be_checked()
        expect(restore.get_by_role("textbox", name="Gebruikersnaam")).to_have_value("root")
        expect(restore.get_by_role("button", name="Terugzetten")).to_be_disabled()
        restore.get_by_role("button", name="Annuleren").click()
    finally:
        options(server, admin, url="", interval_hours=24)
        httpd.shutdown()
