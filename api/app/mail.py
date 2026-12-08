"""Mail (plugin `mail`, docs/mail.md): een eigen mailclient in de web-app, voor je bestaande
mailbox (IMAP om te lezen, SMTP om te versturen). Het platform is geen mailserver: de mails blijven
op je eigen server (Gmail, Outlook, je provider, een eigen Dovecot …).

- Accounts staan in setting "mail_accounts" ({user_id: [account, …]}, geen migratie). Het
  wachtwoord versleuteld zoals de sleutel van TMDB (AES-GCM met een sleutel uit het app-geheim,
  app/media/providers/secrets.py), met de id van het account als associated data. Het gaat nooit
  terug naar de browser.
- IMAP en SMTP met de standaardbibliotheek (imaplib, smtplib) in een thread: geen extra pakket.
  Elke vraag opent een eigen verbinding (TLS, of STARTTLS op poort 587/143) en sluit ze weer: niets
  op de achtergrond, dus uit of ongebruikt kost het niets.
- Een mail tonen: de tekst. Een mail met alleen HTML wordt hier tekst (tags weg, links als
  "tekst (adres)"): geen HTML van buiten in de web-app, dus geen scripts, trackers of
  externe afbeeldingen. Bijlagen downloaden kan, als bestand (Content-Disposition: attachment).
"""

from __future__ import annotations

import email
import email.policy
import imaplib
import re
import smtplib
import ssl
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, getaddresses, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.media.providers.secrets import seal, unseal
from app.models import Setting

KEY = "mail_accounts"
PAGE = 50
TIMEOUT = 20
MAX_ACCOUNTS = 10


class MailError(Exception):
    """Een vaste fout voor de gebruiker (code), nooit de tekst van de server."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- accounts -------------------------------------------------------------------------------


@dataclass
class Account:
    id: str
    name: str
    email: str
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    username: str
    password: str  # ontsleuteld, alleen in het geheugen
    # auto: 465 = TLS, 25 = zonder, anders STARTTLS; none: zonder versleuteling (alleen voor een
    # relay in je eigen netwerk, zoals de Postfix-relay van ClusterForge op poort 25)
    smtp_security: str = "auto"
    # Uit: versturen zonder login (een relay die je netwerk vertrouwt)
    smtp_login: bool = True

    def smtp_mode(self) -> str:
        if self.smtp_security in ("tls", "starttls", "none"):
            return self.smtp_security
        return {465: "tls", 25: "none"}.get(self.smtp_port, "starttls")

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "imap_host": self.imap_host,
            "imap_port": self.imap_port,
            "smtp_host": self.smtp_host,
            "smtp_port": self.smtp_port,
            "username": self.username,
            "smtp_security": self.smtp_security,
            "smtp_login": self.smtp_login,
        }


async def _all(session: AsyncSession) -> tuple[Setting | None, dict[str, list[dict]]]:
    row = await session.get(Setting, KEY, populate_existing=True)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return row, {k: list(v) for k, v in value.items() if isinstance(v, list)}


def _from_row(settings: Settings, raw: dict[str, Any]) -> Account:
    return Account(
        id=str(raw["id"]),
        name=str(raw.get("name") or ""),
        email=str(raw.get("email") or ""),
        imap_host=str(raw.get("imap_host") or ""),
        imap_port=int(raw.get("imap_port") or 993),
        smtp_host=str(raw.get("smtp_host") or ""),
        smtp_port=int(raw.get("smtp_port") or 465),
        username=str(raw.get("username") or ""),
        password=unseal(settings, "mail:" + str(raw["id"]), raw.get("secret")) or "",
        smtp_security=str(raw.get("smtp_security") or "auto"),
        smtp_login=bool(raw.get("smtp_login", True)),
    )


async def accounts(session: AsyncSession, settings: Settings, user_id: uuid.UUID) -> list[Account]:
    _, everyone = await _all(session)
    return [_from_row(settings, a) for a in everyone.get(str(user_id), [])]


async def account(
    session: AsyncSession, settings: Settings, user_id: uuid.UUID, account_id: str
) -> Account:
    for a in await accounts(session, settings, user_id):
        if a.id == account_id:
            return a
    raise MailError("not_found")


async def save(
    session: AsyncSession,
    settings: Settings,
    user_id: uuid.UUID,
    data: dict[str, Any],
    account_id: str | None = None,
) -> Account:
    """Een account bewaren (nieuw, of bijwerken met account_id). Leeg wachtwoord bij bijwerken =
    het oude houden."""
    row, everyone = await _all(session)
    mine = everyone.get(str(user_id), [])
    password = data.pop("password", "") or ""
    if account_id is None:
        if len(mine) >= MAX_ACCOUNTS:
            raise MailError("too_many")
        entry: dict[str, Any] = {"id": uuid.uuid4().hex}
        mine.append(entry)
    else:
        found = [a for a in mine if a.get("id") == account_id]
        if not found:
            raise MailError("not_found")
        entry = found[0]
    entry.update({k: v for k, v in data.items() if k != "id"})
    if password:
        entry["secret"] = seal(settings, "mail:" + entry["id"], password)
    everyone[str(user_id)] = mine
    if row is None:
        session.add(Setting(key=KEY, value=everyone))
    else:
        row.value = everyone
    await session.commit()
    return _from_row(settings, entry)


async def remove(session: AsyncSession, user_id: uuid.UUID, account_id: str) -> None:
    row, everyone = await _all(session)
    mine = everyone.get(str(user_id), [])
    left = [a for a in mine if a.get("id") != account_id]
    if row is None or len(left) == len(mine):
        raise MailError("not_found")
    everyone[str(user_id)] = left
    row.value = everyone
    await session.commit()


# --- IMAP (synchroon: via asyncio.to_thread) ---------------------------------------------


def _imap(a: Account) -> imaplib.IMAP4:
    try:
        if a.imap_port == 143:
            conn: imaplib.IMAP4 = imaplib.IMAP4(a.imap_host, a.imap_port, timeout=TIMEOUT)
            conn.starttls(ssl.create_default_context())
        else:
            conn = imaplib.IMAP4_SSL(
                a.imap_host, a.imap_port, ssl_context=ssl.create_default_context(), timeout=TIMEOUT
            )
    except (OSError, imaplib.IMAP4.error) as e:
        raise MailError("unreachable") from e
    try:
        conn.login(a.username, a.password)
    except imaplib.IMAP4.error as e:
        _close(conn)
        raise MailError("auth") from e
    return conn


def _close(conn: imaplib.IMAP4) -> None:
    try:
        conn.logout()
    except Exception:  # noqa: BLE001 - weg is weg
        pass


_LIST = re.compile(rb'^\((?P<flags>[^)]*)\) (?:"[^"]*"|NIL) (?P<name>.+)$')


def _unquote(raw: bytes) -> str:
    name = raw.decode("utf-8", "replace").strip()
    if name.startswith('"') and name.endswith('"'):
        name = name[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return name


def _quote(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"') + '"'


def folders(a: Account) -> list[dict[str, Any]]:
    """De mappen: naam en soort (inbox, sent, drafts, trash, junk, archive of leeg)."""
    conn = _imap(a)
    try:
        typ, data = conn.list()
        if typ != "OK":
            raise MailError("server")
        out = []
        for line in data:
            if not isinstance(line, bytes) or not (m := _LIST.match(line)):
                continue
            flags = m["flags"].decode().lower()
            if "\\noselect" in flags or "\\nonexistent" in flags:
                continue
            name = _unquote(m["name"])
            use = "inbox" if name.upper() == "INBOX" else ""
            for kind in ("sent", "drafts", "trash", "junk", "archive"):
                if f"\\{kind}" in flags:
                    use = kind
            out.append({"name": name, "use": use})
        out.sort(key=lambda f: (f["use"] != "inbox", f["use"] == "", f["name"].lower()))
        return out
    finally:
        _close(conn)


def _header(msg: email.message.Message, name: str) -> str:
    value = msg.get(name)
    return str(value) if value is not None else ""


def _date(msg: email.message.Message) -> str | None:
    try:
        when = parsedate_to_datetime(_header(msg, "Date"))
    except (TypeError, ValueError, IndexError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when.astimezone(UTC).isoformat()


_FETCH_UID = re.compile(rb"UID (\d+)")
_FLAGS = re.compile(rb"FLAGS \(([^)]*)\)")


def messages(a: Account, folder: str, page: int = 0) -> dict[str, Any]:
    """De nieuwste mails van een map (PAGE per pagina): uid, van, onderwerp, datum, gelezen."""
    conn = _imap(a)
    try:
        typ, data = conn.select(_quote(folder), readonly=True)
        if typ != "OK":
            raise MailError("folder")
        total = int(data[0] or 0)
        typ, data = conn.uid("SEARCH", "ALL")
        uids = (data[0] or b"").split() if typ == "OK" else []
        uids.reverse()
        part = uids[page * PAGE : (page + 1) * PAGE]
        items: list[dict[str, Any]] = []
        if part:
            typ, data = conn.uid(
                "FETCH",
                b",".join(part).decode(),
                "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE)])",
            )
            for entry in data:
                if not isinstance(entry, tuple):
                    continue
                meta, raw = entry
                uid = _FETCH_UID.search(meta)
                flags = _FLAGS.search(meta)
                head = email.message_from_bytes(raw, policy=email.policy.default)
                items.append(
                    {
                        "uid": int(uid[1]) if uid else 0,
                        "from": _header(head, "From"),
                        "subject": _header(head, "Subject"),
                        "date": _date(head),
                        "seen": bool(flags and b"\\Seen" in flags[1]),
                    }
                )
            order = {int(u): i for i, u in enumerate(part)}
            items.sort(key=lambda m: order.get(m["uid"], 0))
        return {"total": total, "page": page, "items": items}
    finally:
        _close(conn)


def _fetch(conn: imaplib.IMAP4, folder: str, uid: int, *, readonly: bool) -> bytes:
    typ, _ = conn.select(_quote(folder), readonly=readonly)
    if typ != "OK":
        raise MailError("folder")
    typ, data = conn.uid("FETCH", str(uid), "(BODY.PEEK[])")
    for entry in data or []:
        if isinstance(entry, tuple):
            return entry[1]
    raise MailError("not_found")


class _Text(HTMLParser):
    """HTML naar leesbare tekst: blokken op een eigen regel, links als "tekst (adres)", geen
    script of style."""

    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "hr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0
        self.href: list[str | None] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head"):
            self.skip += 1
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag == "li":
            self.out.append("• ")
        if tag == "a":
            self.href.append(dict(attrs).get("href"))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head"):
            self.skip = max(0, self.skip - 1)
        if tag == "a" and self.href:
            href = self.href.pop()
            if href and href.startswith(("http://", "https://", "mailto:")):
                self.out.append(f" ({href})")
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", data))


def html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    p.close()
    lines = [line.strip() for line in "".join(p.out).splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def parse(raw: bytes) -> dict[str, Any]:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(msg, EmailMessage)
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        try:
            content = body.get_content()
        except (LookupError, ValueError):
            content = ""
        text = html_to_text(content) if body.get_content_type() == "text/html" else content
    files = []
    for i, part in enumerate(msg.iter_attachments()):
        payload = part.get_payload(decode=True) or b""
        files.append(
            {
                "index": i,
                "name": part.get_filename() or f"bijlage-{i + 1}",
                "type": part.get_content_type(),
                "size": len(payload),
            }
        )
    return {
        "from": _header(msg, "From"),
        "to": _header(msg, "To"),
        "cc": _header(msg, "Cc"),
        "subject": _header(msg, "Subject"),
        "date": _date(msg),
        "message_id": _header(msg, "Message-ID"),
        "text": text,
        "attachments": files,
    }


def read(a: Account, folder: str, uid: int) -> dict[str, Any]:
    """Een mail lezen (en als gelezen markeren)."""
    conn = _imap(a)
    try:
        raw = _fetch(conn, folder, uid, readonly=False)
        conn.uid("STORE", str(uid), "+FLAGS", "(\\Seen)")
        return {"uid": uid, **parse(raw)}
    finally:
        _close(conn)


def attachment(a: Account, folder: str, uid: int, index: int) -> tuple[str, str, bytes]:
    conn = _imap(a)
    try:
        raw = _fetch(conn, folder, uid, readonly=True)
    finally:
        _close(conn)
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(msg, EmailMessage)
    for i, part in enumerate(msg.iter_attachments()):
        if i == index:
            name = part.get_filename() or f"bijlage-{i + 1}"
            return name, part.get_content_type(), part.get_payload(decode=True) or b""
    raise MailError("not_found")


def delete(a: Account, folder: str, uid: int) -> None:
    """Naar de prullenbak van de server (de map met \\Trash), of weg als je al in de prullenbak
    zit of er geen is."""
    trash = next((f["name"] for f in folders(a) if f["use"] == "trash"), None)
    conn = _imap(a)
    try:
        typ, _ = conn.select(_quote(folder))
        if typ != "OK":
            raise MailError("folder")
        if trash and trash != folder:
            typ, _ = conn.uid("COPY", str(uid), _quote(trash))
            if typ != "OK":
                raise MailError("server")
        conn.uid("STORE", str(uid), "+FLAGS", "(\\Deleted)")
        conn.expunge()
    finally:
        _close(conn)


# --- SMTP ------------------------------------------------------------------------------------


def _addresses(value: str) -> list[str]:
    return [addr for _, addr in getaddresses([value]) if "@" in addr]


def build(
    a: Account, to: str, cc: str, subject: str, text: str, reply_to: str = ""
) -> EmailMessage:
    subject = " ".join(subject.splitlines())
    reply_to = "".join(reply_to.split())
    msg = EmailMessage()
    msg["From"] = formataddr((a.name, a.email)) if a.name else a.email
    msg["To"] = ", ".join(_addresses(to))
    if cc.strip():
        msg["Cc"] = ", ".join(_addresses(cc))
    msg["Subject"] = subject
    msg["Date"] = email.utils.format_datetime(datetime.now(UTC))
    msg["Message-ID"] = make_msgid(domain=a.email.rpartition("@")[2] or None)
    if reply_to:
        msg["In-Reply-To"] = reply_to
        msg["References"] = reply_to
    msg.set_content(text)
    return msg


def _smtp(host: str, port: int, mode: str) -> smtplib.SMTP:
    try:
        if mode == "tls":
            return smtplib.SMTP_SSL(
                host, port, timeout=TIMEOUT, context=ssl.create_default_context()
            )
        server = smtplib.SMTP(host, port, timeout=TIMEOUT)
        if mode == "starttls":
            server.starttls(context=ssl.create_default_context())
        return server
    except (OSError, smtplib.SMTPException) as e:
        raise MailError("unreachable") from e


def _deliver(server: smtplib.SMTP, msg: EmailMessage, rcpt: list[str], login=None) -> None:
    try:
        if login is not None:
            try:
                server.login(*login)
            except smtplib.SMTPAuthenticationError as e:
                raise MailError("auth") from e
        try:
            server.send_message(msg, to_addrs=rcpt)
        except smtplib.SMTPException as e:
            raise MailError("send") from e
    finally:
        try:
            server.quit()
        except Exception:  # noqa: BLE001
            pass


def send(a: Account, msg: EmailMessage) -> None:
    rcpt = _addresses(str(msg.get("To", ""))) + _addresses(str(msg.get("Cc", "")))
    if not rcpt:
        raise MailError("no_recipient")
    server = _smtp(a.smtp_host, a.smtp_port, a.smtp_mode())
    _deliver(server, msg, rcpt, (a.username, a.password) if a.smtp_login else None)
    # Een kopie in Verzonden (de meeste servers doen dat niet zelf); mislukt = geen fout
    try:
        sent = next((f["name"] for f in folders(a) if f["use"] == "sent"), None)
        if sent:
            conn = _imap(a)
            try:
                conn.append(_quote(sent), "(\\Seen)", None, msg.as_bytes())
            finally:
                _close(conn)
    except MailError:
        pass


# --- meldingen per mail via de relay (haak notification_added) --------------------------------


def relay_of(state: dict[str, dict[str, Any]]) -> tuple[str, int] | None:
    """De relay uit de instellingen van de plugin (bv. de Postfix-relay van ClusterForge)."""
    from app import plugins

    opts = plugins.options_of(state, "mail")
    host = str(opts.get("relay_host") or "").strip()
    return (host, int(opts.get("relay_port") or 25)) if host else None


def notify_by_mail(state, bind, users, kind: str, params: dict[str, Any], link: str | None):
    """Haak notification_added: elke melding ook als mail naar de ontvanger, via de relay. Alleen
    als de beheerder dat aanzette en er een relay is; anders niets (None)."""
    from app import notify, plugins

    opts = plugins.options_of(state, "mail")
    relay = relay_of(state)
    if not opts.get("notify_mail") or relay is None or notify.quiet(kind, params):
        return None
    sender = str(opts.get("sender") or "").strip()
    base = str(opts.get("platform_url") or "").strip().rstrip("/")
    return _notify(bind, relay, sender, base, list(users), kind, params, link)


async def _notify(bind, relay, sender, base, users, kind, params, link) -> None:
    import asyncio

    from sqlalchemy import select

    from app.models import User
    from app.notify_text import _TEXT, lang_of, text

    async with AsyncSession(bind) as session:
        rows = (
            await session.execute(
                select(User.email, User.locale).where(
                    User.id.in_(users), User.disabled_at.is_(None)
                )
            )
        ).all()
    for address, locale in rows:
        if not address or "@" not in address:
            continue
        lang = lang_of(locale)
        _, body = text(kind, params, lang)
        msg = EmailMessage()
        msg["From"] = sender or f"platform@{relay[0]}"
        msg["To"] = address
        msg["Subject"] = f"{_TEXT[lang]['title']}: {' '.join(body.splitlines())[:150]}"
        msg["Date"] = email.utils.format_datetime(datetime.now(UTC))
        msg["Message-ID"] = make_msgid()
        msg.set_content(body + (f"\n\n{base}{link}\n" if link and base else "\n"))
        server = await asyncio.to_thread(_smtp, relay[0], relay[1], "none")
        await asyncio.to_thread(_deliver, server, msg, [address])
