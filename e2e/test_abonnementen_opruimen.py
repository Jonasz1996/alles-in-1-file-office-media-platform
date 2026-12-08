"""Agenda-abonnementen in Beheer → Beveiliging (bugfixronde 1 van 8/12: "agenda-abonnement met
fout recycleapp (oude afvalkalender-poging?) → opruimen of fout tonen met knop").

1. Een half abonnement van een afvalkalender die bij het toevoegen misliep (vóór 8-12 kon dat
   blijven staan; hier nagebootst in de database): de bron heet "Afvalkalender (recycleapp.be)",
   de stand zegt dat het nooit iets ophaalde, en bovenaan staat "Mislukte pogingen opruimen".
2. Een gewoon abonnement met een fout: "Opnieuw proberen" haalt het op en de fout is weg.
3. Opruimen haalt alleen de mislukte poging weg.

Geen echte recycleapp.be: de afvalkalender wordt niet opnieuw opgehaald, het iCal-adres is een
kleine server in de test (op het eigen netwerkadres: loopback weigert de server altijd).
"""

from __future__ import annotations

import socket
import sqlite3
import threading
import uuid
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from playwright.sync_api import expect

ICS = (
    b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//test//NL\r\n"
    b"BEGIN:VEVENT\r\nUID:a@test\r\nDTSTAMP:20261201T000000Z\r\n"
    b"DTSTART;VALUE=DATE:20261224\r\nDTEND;VALUE=DATE:20261225\r\nSUMMARY:Kerstavond\r\n"
    b"END:VEVENT\r\nEND:VCALENDAR\r\n"
)


class Feed(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - naam van http.server
        self.send_response(200)
        self.send_header("Content-Type", "text/calendar")
        self.send_header("Content-Length", str(len(ICS)))
        self.end_headers()
        self.wfile.write(ICS)

    def log_message(self, *args: Any) -> None:
        pass


def lan_ip() -> str:
    """Een eigen adres buiten loopback: de server weigert 127.0.0.1 voor abonnementen, ook voor
    een beheerder (wel een adres in het eigen netwerk). Er gaat geen pakket weg."""
    with closing(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) as s:
        try:
            s.connect(("10.255.255.255", 1))
        except OSError:
            pytest.skip("geen netwerkadres")
        ip = s.getsockname()[0]
    if ip.startswith("127."):
        pytest.skip("alleen loopback")
    return ip


def change(media: Any, collection: str, sql: str, *args: Any, empty: bool = False) -> None:
    """Eén abonnement in de database aanpassen (de id zoals SQLite hem bewaart); empty: ook
    zijn items weg."""
    with closing(sqlite3.connect(media.server.data_dir / "platform.db", timeout=10)) as conn:
        for (cid,) in conn.execute("SELECT id FROM dav_collection").fetchall():
            value = uuid.UUID(bytes=cid) if isinstance(cid, bytes) else uuid.UUID(str(cid))
            if str(value) == collection:
                conn.execute(sql.format(where="id = ?"), (*args, cid))
                if empty:
                    conn.execute("DELETE FROM dav_object WHERE collection_id = ?", (cid,))
                conn.commit()
                return
    raise AssertionError(f"abonnement {collection} niet gevonden")


@pytest.mark.media
def test_mislukte_poging_opruimen_en_opnieuw_proberen(media, media_browsers):
    ip = lan_ip()
    server = ThreadingHTTPServer((ip, 0), Feed)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://{ip}:{server.server_address[1]}"
    try:
        admin = media.admin

        def subscribe(path: str, name: str) -> str:
            body = {"url": f"{base}/{path}", "name": name}
            r = media.server.call(
                admin, "POST", "/api/v1/agenda/subscriptions", json=body, expect=201
            )
            return r.json()["id"]

        oud = subscribe("oud.ics", "Afvalkalender oud")
        school = subscribe("school.ics", "School test")
        # 1. de oude afvalkalender: nooit gelukt, met de fout van toen
        change(
            media, oud,
            "UPDATE dav_collection SET source_url = ?, source_hash = NULL, refresh_error = ? "
            "WHERE {where}",
            "afval:recycleapp?zip=9506-1&street=straat-2&nr=12",
            "recycleapp.be gaf 400: Invalid street", empty=True,
        )  # fmt: skip
        # 2. een gewoon abonnement met een fout (het adres gaf even 404)
        change(
            media, school,
            "UPDATE dav_collection SET refresh_error = ? WHERE {where}", "Het adres gaf 404",
        )  # fmt: skip

        page = media_browsers.context_as(admin).new_page()
        page.goto("/beheer/beveiliging")
        block = page.locator("[data-admin=subscriptions]")
        old_row = block.locator("tr", has_text="Afvalkalender oud")
        expect(old_row).to_contain_text("Afvalkalender (recycleapp.be)")
        expect(old_row).to_contain_text("recycleapp.be gaf 400: Invalid street")
        expect(old_row).to_contain_text("nog nooit iets op")
        expect(old_row).to_have_attribute("data-stale", "")
        stale = block.locator("[data-subscriptions=stale]")
        expect(stale).to_contain_text("1 abonnement haalde nog nooit iets op")
        block.screenshot(path=str(media.server.data_dir.parent / "abonnementen-beheer.png"))

        # 2. opnieuw proberen
        school_row = block.locator("tr", has_text="School test")
        expect(school_row).to_contain_text("Fout: Het adres gaf 404")
        school_row.get_by_role("button", name="Opnieuw proberen").click()
        expect(
            page.locator(".toast-message", has_text='"School test" is opgehaald')
        ).to_be_visible()
        expect(school_row).not_to_contain_text("Fout")
        expect(school_row.get_by_role("button", name="Opnieuw proberen")).to_have_count(0)

        # 3. opruimen: alleen de mislukte poging
        stale.get_by_role("button", name="Mislukte pogingen opruimen").click()
        dialog = page.get_by_role("dialog")
        expect(dialog).to_contain_text("1 abonnement dat nog nooit iets ophaalde weghalen?")
        dialog.get_by_role("button", name="Mislukte pogingen opruimen").click()
        expect(
            page.locator(".toast-message", has_text="1 mislukte poging opgeruimd")
        ).to_be_visible()
        expect(old_row).to_have_count(0)
        expect(stale).to_have_count(0)
        expect(school_row).to_be_visible()
        url = f"/api/v1/admin/agenda/subscriptions/{school}"
        media.server.call(admin, "DELETE", url, expect=204)
    finally:
        server.shutdown()
