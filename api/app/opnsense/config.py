"""De config van OPNsense (plugin opnsense): nakijken, gegevens, versleutelen, vergelijken.

- `info(data)`: is dit een config.xml van OPNsense (wortel <opnsense>)? Met de naam van de
  firewall en de laatste wijziging (<revision>: tijd, gebruiker, omschrijving). Een DOCTYPE of
  entiteit weigert het meteen ("billion laughs"), zoals elders in het platform.
- `decrypt(data, wachtwoord)` / `encrypt(xml, wachtwoord)`: het formaat van een versleutelde
  export van OPNsense (System → Configuration → Backups, ook de back-ups naar Nextcloud of
  Google Drive): "---- BEGIN config.xml ----", kopregels, base64 van `openssl enc -aes-256-cbc
  -md sha512 -pbkdf2 -iter 100000` ("Salted__" + zout). Oudere exports (vóór 21.7) gebruiken
  EVP_BytesToKey met md5 zonder PBKDF2; ook die leest dit. Een versleutelde download van hier
  zet OPNsense zelf terug (vinkje "Decrypt").
- `seal` / `unseal`: hoe een versie in de database staat (opnsense_backup.content): zlib en
  AES-GCM met een sleutel uit het app-geheim (HKDF, eigen info), de id van de versie als
  associated data. Er staan wachtwoord-hashes, VPN-sleutels en certificaten in de config.
- `diff(a, b)`: wat er tussen twee versies veranderde (unified diff, zoals OPNsense zelf).
"""

from __future__ import annotations

import base64
import binascii
import difflib
import hashlib
import os
import re
import uuid
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from datetime import UTC, datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.config import Settings

# Een config met RRD-gegevens (export uit de webinterface) kan groot worden
MAX_BYTES = 50 * 1024 * 1024
BEGIN = "---- BEGIN config.xml ----"
END = "---- END config.xml ----"
ITERATIONS = 100_000
HASHES = {"md5", "sha1", "sha256", "sha512"}
INFO = b"platform opnsense backups v1"
SEAL_VERSION = 1
DIFF_LINES = 4000


class ConfigError(Exception):
    """Een vaste fout (code en Nederlandse tekst) voor de API."""

    def __init__(self, code: str, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


@dataclass(frozen=True)
class Info:
    hostname: str
    revision_time: str
    revision_at: datetime | None
    revision_user: str
    revision_desc: str


def _text(root: ET.Element, path: str, limit: int) -> str:
    el = root.find(path)
    return (el.text or "").strip()[:limit] if el is not None else ""


def info(data: bytes) -> Info:
    """De gegevens van een config.xml, of ConfigError als het er geen van OPNsense is."""
    if len(data) > MAX_BYTES:
        raise ConfigError("opnsense_too_large", "Te groot voor een config (hooguit 50 MB)", 413)
    if is_encrypted(data):
        raise ConfigError("opnsense_encrypted", "Dit bestand is versleuteld: geef het wachtwoord")
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise ConfigError("opnsense_invalid", "Dit is geen config van OPNsense")
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise ConfigError("opnsense_invalid", "Dit is geen config van OPNsense") from None
    if root.tag != "opnsense":
        raise ConfigError("opnsense_invalid", "Dit is geen config van OPNsense")
    host = _text(root, "system/hostname", 120)
    domain = _text(root, "system/domain", 120)
    when = _text(root, "revision/time", 40)
    at: datetime | None = None
    if re.fullmatch(r"\d{1,12}(\.\d{1,9})?", when):
        try:
            at = datetime.fromtimestamp(float(when), UTC)
        except (OverflowError, OSError, ValueError):
            at = None
    return Info(
        hostname=f"{host}.{domain}" if host and domain else host,
        revision_time=when if at is not None else "",
        revision_at=at,
        revision_user=_text(root, "revision/username", 200),
        revision_desc=_text(root, "revision/description", 500),
    )


# --- het formaat van een versleutelde export van OPNsense -------------------------------------


def is_encrypted(data: bytes) -> bool:
    return data.lstrip()[: len(BEGIN)] == BEGIN.encode()


def _evp_bytes_to_key(name: str, password: bytes, salt: bytes, size: int) -> bytes:
    """Hoe `openssl enc` zonder -pbkdf2 een sleutel maakt (één ronde, zoals OpenSSL)."""
    out, prev = b"", b""
    while len(out) < size:
        prev = hashlib.new(name, prev + password + salt).digest()
        out += prev
    return out[:size]


def decrypt(data: bytes, password: str) -> bytes:
    """De XML uit een versleutelde export, of ConfigError (verkeerd wachtwoord, ander formaat)."""
    if len(data) > MAX_BYTES * 2:
        raise ConfigError("opnsense_too_large", "Te groot voor een config (hooguit 50 MB)", 413)
    cipher, name, rounds = "aes-256-cbc", "md5", 0
    body: list[str] = []
    for line in data.decode("ascii", "replace").splitlines():
        if BEGIN in line or END in line:
            continue
        if ":" in line:
            header, value = line.split(":", 2)[:2]
            header, value = header.strip().lower(), value.strip()
            if header == "cipher":
                cipher = value.lower()
            elif header == "hash":
                name = value.lower()
            elif header == "pbkdf2":
                rounds = int(value) if value.isdigit() else -1
            continue
        body.append(line.strip())
    if cipher != "aes-256-cbc" or name not in HASHES or not 0 <= rounds <= 10_000_000:
        raise ConfigError("opnsense_cipher", "Deze versleuteling van OPNsense kennen we niet")
    try:
        raw = base64.b64decode("".join(body), validate=False)
    except (binascii.Error, ValueError):
        raw = b""
    if raw[:8] != b"Salted__" or len(raw) < 32 or (len(raw) - 16) % 16:
        raise ConfigError("opnsense_invalid", "Dit is geen versleutelde config van OPNsense")
    salt, ct = raw[8:16], raw[16:]
    secret = password.split("\n", 1)[0].encode()
    if rounds:
        material = hashlib.pbkdf2_hmac(name, secret, salt, rounds, 48)
    else:
        material = _evp_bytes_to_key(name, secret, salt, 48)
    dec = Cipher(algorithms.AES(material[:32]), modes.CBC(material[32:])).decryptor()
    plain = dec.update(ct) + dec.finalize()
    unpad = padding.PKCS7(128).unpadder()
    try:
        xml = unpad.update(plain) + unpad.finalize()
    except ValueError:
        raise ConfigError("opnsense_password", "Verkeerd wachtwoord voor dit bestand") from None
    if not xml.lstrip().startswith(b"<"):
        raise ConfigError("opnsense_password", "Verkeerd wachtwoord voor dit bestand")
    return xml


def encrypt(xml: bytes, password: str) -> bytes:
    """Zoals OPNsense een export versleutelt: hij zet dit zelf terug met het wachtwoord."""
    salt = os.urandom(8)
    material = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, ITERATIONS, 48)
    pad = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(material[:32]), modes.CBC(material[32:])).encryptor()
    ct = enc.update(pad.update(xml) + pad.finalize()) + enc.finalize()
    text = base64.b64encode(b"Salted__" + salt + ct).decode()
    lines = [text[i : i + 76] for i in range(0, len(text), 76)]
    return (
        f"{BEGIN}\nVersion: OPNsense\nCipher: AES-256-CBC\nPBKDF2: {ITERATIONS}\n"
        "Hash: SHA512\n\n" + "\n".join(lines) + f"\n{END}\n"
    ).encode()


# --- versleuteld in de database -----------------------------------------------------------------


def _aead(settings: Settings) -> AESGCM:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=INFO).derive(
        settings.secret().encode()
    )
    return AESGCM(key)


def seal(settings: Settings, ident: uuid.UUID, xml: bytes) -> bytes:
    nonce = os.urandom(12)
    ct = _aead(settings).encrypt(nonce, zlib.compress(xml, 6), ident.bytes)
    return bytes([SEAL_VERSION]) + nonce + ct


def unseal(settings: Settings, ident: uuid.UUID, blob: bytes) -> bytes:
    if not blob or blob[0] != SEAL_VERSION or len(blob) < 30:
        raise ConfigError("opnsense_unreadable", "Deze versie is niet te lezen", 500)
    try:
        packed = _aead(settings).decrypt(blob[1:13], blob[13:], ident.bytes)
        inflate = zlib.decompressobj()
        xml = inflate.decompress(packed, MAX_BYTES + 1)
    except (InvalidTag, zlib.error):
        raise ConfigError(
            "opnsense_unreadable", "Deze versie is niet te lezen (een ander app-geheim?)", 500
        ) from None
    if len(xml) > MAX_BYTES:
        raise ConfigError("opnsense_unreadable", "Deze versie is niet te lezen", 500)
    return xml


# --- vergelijken --------------------------------------------------------------------------------


def diff(old: bytes, new: bytes, old_name: str, new_name: str) -> dict:
    """Wat er veranderde van `old` naar `new`: de regels van een unified diff (hooguit
    DIFF_LINES), en hoeveel regels erbij en eraf."""
    lines = list(
        difflib.unified_diff(
            old.decode("utf-8", "replace").splitlines(),
            new.decode("utf-8", "replace").splitlines(),
            old_name,
            new_name,
            lineterm="",
            n=3,
        )
    )
    added = sum(1 for x in lines if x.startswith("+") and not x.startswith("+++"))
    removed = sum(1 for x in lines if x.startswith("-") and not x.startswith("---"))
    return {
        "lines": lines[:DIFF_LINES],
        "cut": len(lines) > DIFF_LINES,
        "added": added,
        "removed": removed,
    }


def file_name(hostname: str, at: datetime) -> str:
    """Zoals OPNsense een download noemt: config-<host>-<jjjjmmdduummss>.xml (`at` al in de
    tijdzone van het platform)."""
    host = re.sub(r"[^A-Za-z0-9.-]", "", hostname)[:120] or "opnsense"
    return f"config-{host}-{at.strftime('%Y%m%d%H%M%S')}.xml"
