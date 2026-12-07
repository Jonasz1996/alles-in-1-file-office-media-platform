"""Mail (plugin mail; app/mail.py, routers/mail.py, docs/mail.md). De mailserver zelf is
nagebootst: de functies die IMAP en SMTP spreken worden vervangen."""

from __future__ import annotations

from email.message import EmailMessage

import pytest
from sqlalchemy import select

from app import mail
from app.main import app
from app.models import Setting, User
from app.plugins import catalog, runtime
from tests.conftest import ADMIN
from tests.factories import maker

pytestmark = pytest.mark.anyio
API = "/api/v1/mail"
ACCOUNT = {
    "name": "Jonas",
    "email": "jonas@voorbeeld.nl",
    "imap_host": "imap.voorbeeld.nl",
    "imap_port": 993,
    "smtp_host": "smtp.voorbeeld.nl",
    "smtp_port": 465,
    "username": "jonas@voorbeeld.nl",
    "password": "geheim-wachtwoord-123",
}


def test_manifest():
    p = catalog.by_id()["mail"]
    assert p.builtin and p.default_on and p.routers == ("app.routers.mail:router",)


def _mail(html: bool = False) -> bytes:
    msg = EmailMessage()
    msg["From"] = "Eva <eva@voorbeeld.nl>"
    msg["To"] = "jonas@voorbeeld.nl"
    msg["Subject"] = "Foto's"
    msg["Date"] = "Sat, 05 Dec 2026 10:00:00 +0100"
    if html:
        msg.set_content(
            "<html><head><style>p{}</style></head><body><p>Hallo <b>Jonas</b></p>"
            '<script>alert(1)</script><p>Zie <a href="https://x.be/a">hier</a></p></body></html>',
            subtype="html",
        )
    else:
        msg.set_content("Hallo Jonas\n")
    msg.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="a.pdf")
    return msg.as_bytes()


def test_tekst_en_bijlagen():
    out = mail.parse(_mail())
    assert out["subject"] == "Foto's" and out["text"] == "Hallo Jonas\n"
    assert out["date"] == "2026-12-05T09:00:00+00:00"
    assert out["attachments"] == [
        {"index": 0, "name": "a.pdf", "type": "application/pdf", "size": 8}
    ]


def test_html_wordt_tekst_zonder_script():
    text = mail.parse(_mail(html=True))["text"]
    assert text == "Hallo Jonas\n\nZie hier (https://x.be/a)"
    assert "alert" not in text and "p{}" not in text


def test_geen_kopregels_via_onderwerp():
    a = mail.Account("1", "Jonas", "jonas@voorbeeld.nl", "i", 993, "s", 465, "u", "p")
    msg = mail.build(a, "eva@voorbeeld.nl, fout", "", "Hoi\r\nBcc: x@y.z", "tekst")
    assert msg["Subject"] == "Hoi Bcc: x@y.z" and msg["Bcc"] is None
    assert msg["To"] == "eva@voorbeeld.nl" and msg["From"] == "Jonas <jonas@voorbeeld.nl>"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


@pytest.fixture
def server(monkeypatch):
    """Een nagebootste mailserver: wat er gevraagd en verstuurd werd."""
    seen: dict[str, list] = {"login": [], "sent": [], "deleted": []}

    def folders(a):
        seen["login"].append((a.username, a.password))
        if a.password != ACCOUNT["password"] and a.password != "nieuw-wachtwoord-1":
            raise mail.MailError("auth")
        return [{"name": "INBOX", "use": "inbox"}, {"name": "Sent", "use": "sent"}]

    monkeypatch.setattr(mail, "folders", folders)
    monkeypatch.setattr(
        mail,
        "messages",
        lambda a, folder, page: {
            "total": 1,
            "page": page,
            "items": [{"uid": 7, "from": "Eva", "subject": "Foto's", "date": None, "seen": False}],
        },
    )
    monkeypatch.setattr(mail, "read", lambda a, folder, uid: {"uid": uid, **mail.parse(_mail())})
    monkeypatch.setattr(mail, "attachment", lambda a, f, u, i: ("a.pdf", "application/pdf", b"x"))
    monkeypatch.setattr(mail, "delete", lambda a, f, u: seen["deleted"].append((f, u)))
    monkeypatch.setattr(mail, "send", lambda a, msg: seen["sent"].append(msg))
    return seen


async def test_account_lezen_versturen(client, admin, settings, rt, server):
    headers, _ = admin
    bad = {**ACCOUNT, "password": "fout"}
    r = await client.post(f"{API}/accounts", json=bad, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "mail_auth"
    assert (await client.get(f"{API}/accounts", headers=headers)).json() == []

    r = await client.post(f"{API}/accounts", json=ACCOUNT, headers=headers)
    assert r.status_code == 201, r.text
    acc = r.json()
    assert "password" not in acc and "secret" not in acc
    # Het wachtwoord staat versleuteld in de database
    async with maker(settings)() as session:
        row = await session.scalar(select(Setting).where(Setting.key == mail.KEY))
        assert ACCOUNT["password"] not in str(row.value)

    aid = acc["id"]
    r = await client.get(f"{API}/{aid}/folders", headers=headers)
    assert [f["name"] for f in r.json()] == ["INBOX", "Sent"]
    assert server["login"][-1] == (ACCOUNT["username"], ACCOUNT["password"])
    r = await client.get(f"{API}/{aid}/messages?folder=INBOX", headers=headers)
    assert r.json()["items"][0]["uid"] == 7
    r = await client.get(f"{API}/{aid}/message/7", headers=headers)
    assert r.json()["text"] == "Hallo Jonas\n"
    r = await client.get(f"{API}/{aid}/message/7/attachment/0", headers=headers)
    assert r.headers["content-type"] == "application/octet-stream"
    assert r.headers["content-disposition"].startswith("attachment")
    body = {"to": "eva@voorbeeld.nl", "subject": "Re: Foto's", "text": "Mooi!"}
    assert (await client.post(f"{API}/{aid}/send", json=body, headers=headers)).status_code == 204
    assert server["sent"][0]["To"] == "eva@voorbeeld.nl"
    assert (await client.delete(f"{API}/{aid}/message/7", headers=headers)).status_code == 204
    assert server["deleted"] == [("INBOX", 7)]

    # Bijwerken zonder wachtwoord houdt het oude; dan weghalen
    upd = {**ACCOUNT, "password": "", "name": "Werk"}
    r = await client.put(f"{API}/accounts/{aid}", json=upd, headers=headers)
    assert r.status_code == 200 and r.json()["name"] == "Werk"
    assert server["login"][-1][1] == ACCOUNT["password"]
    assert (await client.delete(f"{API}/accounts/{aid}", headers=headers)).status_code == 204
    assert (await client.get(f"{API}/{aid}/folders", headers=headers)).status_code == 404


async def test_uit_is_weg(client, admin, rt, server):
    headers, _ = admin
    assert (await client.get(f"{API}/accounts", headers=headers)).status_code == 200
    r = await client.post("/api/v1/admin/plugins/mail/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(f"{API}/accounts", headers=headers)).status_code == 404


def test_smtp_beveiliging():
    a = mail.Account("1", "", "j@v.nl", "i", 993, "relay", 25, "u", "p")
    assert a.smtp_mode() == "none"
    assert mail.Account("1", "", "j@v.nl", "i", 993, "s", 587, "u", "p").smtp_mode() == "starttls"
    assert mail.Account("1", "", "j@v.nl", "i", 993, "s", 465, "u", "p").smtp_mode() == "tls"
    a.smtp_security = "starttls"
    assert a.smtp_mode() == "starttls"


async def test_meldingen_per_mail_via_de_relay(client, admin, settings, rt, monkeypatch):
    import asyncio

    from app import notify, plugins

    headers, _ = admin
    seen: list = []
    monkeypatch.setattr(mail, "_smtp", lambda host, port, mode: (host, port, mode))
    monkeypatch.setattr(
        mail, "_deliver", lambda server, msg, rcpt, login=None: seen.append((server, msg, rcpt))
    )
    assert (await client.get(f"{API}/relay", headers=headers)).json() == {"relay": None}
    values = {"relay_host": "192.168.10.210", "notify_mail": True, "sender": "s@voorbeeld.nl"}
    r = await client.put(
        "/api/v1/admin/plugins/mail/options", json={"values": values}, headers=headers
    )
    assert r.status_code == 200, r.text
    r = await client.get(f"{API}/relay", headers=headers)
    assert r.json() == {"relay": {"host": "192.168.10.210", "port": 25}}
    async with maker(settings)() as session:
        await plugins.read(session, fresh=True)
        me = await session.scalar(select(User).where(User.email == ADMIN["email"]))
        await notify.add(session, [me.id], "backup", {"state": "failed"})
    await asyncio.gather(*notify._after)
    [(server, msg, rcpt)] = seen
    assert server == ("192.168.10.210", 25, "none") and rcpt == [ADMIN["email"]]
    assert msg["Subject"] == "Platform: Reservekopie mislukt" and msg["From"] == "s@voorbeeld.nl"
