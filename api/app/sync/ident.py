"""De identiteit van het platform als Syncthing-apparaat (plugin `sync`, docs/synchroniseren.md).

Een apparaat-ID is de SHA-256 van het TLS-certificaat (DER), in base32 met een Luhn-teken per
13 tekens, in groepjes van 7: "MFZWI3D-BONSGYC-..." (zoals Syncthing). Het certificaat (ECDSA
P-384, naam "syncthing", 20 jaar) staat in DATA_ROOT/sync; de eerste keer gemaakt. Een
beheerder kan het certificaat van een bestaande Syncthing overnemen: dan houdt het platform dat
ID en hoeven de andere apparaten niets te veranderen.
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app import plugins
from app.config import Settings

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
CERT_NAME = "syncthing"


class BadDeviceId(ValueError):
    pass


def luhn32(s: str) -> str:
    """Het controleteken van Syncthing (Luhn mod 32, met de factor zoals Syncthing hem zet)."""
    factor, total, n = 1, 0, 32
    for ch in s:
        cp = ALPHABET.index(ch)
        addend = factor * cp
        factor = 1 if factor == 2 else 2
        total += addend // n + addend % n
    return ALPHABET[(n - total % n) % n]


def format_id(raw: bytes) -> str:
    s = base64.b32encode(raw).decode().rstrip("=")
    with_check = "".join(s[i : i + 13] + luhn32(s[i : i + 13]) for i in range(0, 52, 13))
    return "-".join(with_check[i : i + 7] for i in range(0, 56, 7))


def parse_id(text: str) -> bytes:
    """De 32 bytes van een apparaat-ID ("XXXXXXX-XXXXXXX-..."); fout = BadDeviceId."""
    s = text.strip().upper().replace("-", "").replace(" ", "")
    s = s.replace("0", "O").replace("1", "I").replace("8", "B")  # tikfouten, zoals Syncthing
    if len(s) == 56:
        parts = [s[i : i + 14] for i in range(0, 56, 14)]
        for p in parts:
            if any(c not in ALPHABET for c in p) or luhn32(p[:13]) != p[13]:
                raise BadDeviceId("controleteken klopt niet")
        s = "".join(p[:13] for p in parts)
    if len(s) != 52 or any(c not in ALPHABET for c in s):
        raise BadDeviceId("geen apparaat-ID")
    return base64.b32decode(s + "====")


def short_id(raw: bytes) -> int:
    """De korte ID (de eerste 8 bytes): die staat in versievectoren."""
    return int.from_bytes(raw[:8], "big")


def short_text(short: int) -> str:
    """Zoals Syncthing hem in een conflictnaam zet: 7 tekens base32."""
    if not short:
        return ""
    return base64.b32encode(short.to_bytes(8, "big")).decode()[:7]


def id_of_der(der: bytes) -> bytes:
    return hashlib.sha256(der).digest()


@dataclass(frozen=True)
class Identity:
    cert_pem: bytes
    key_pem: bytes
    raw: bytes

    @property
    def device_id(self) -> str:
        return format_id(self.raw)

    @property
    def short(self) -> int:
        return short_id(self.raw)


def _dir(settings: Settings) -> Path:
    return plugins.state_dir(settings, "sync")


def new_certificate() -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP384R1())
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Syncthing"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "Automatically Generated"),
            x509.NameAttribute(NameOID.COMMON_NAME, CERT_NAME),
        ]
    )
    now = dt.datetime.now(dt.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(secrets.randbits(63) or 1)
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=20 * 365))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(CERT_NAME)]), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )  # fmt: skip
        .add_extension(
            x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]
            ),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return cert_pem, key_pem


def check_pair(cert_pem: bytes, key_pem: bytes) -> bytes:
    """Controleert dat sleutel en certificaat bij elkaar horen; geeft het ruwe apparaat-ID."""
    try:
        cert = x509.load_pem_x509_certificate(cert_pem)
        key = serialization.load_pem_private_key(key_pem, password=None)
    except (ValueError, TypeError) as e:
        raise BadDeviceId("geen geldig certificaat of sleutel") from e
    pub = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    mine = key.public_key().public_bytes(  # type: ignore[union-attr]
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    if pub != mine:
        raise BadDeviceId("sleutel hoort niet bij het certificaat")
    return id_of_der(cert.public_bytes(serialization.Encoding.DER))


def _write(path: Path, data: bytes, mode: int) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def load(settings: Settings) -> Identity:
    """Het certificaat van het platform; de eerste keer gemaakt."""
    d = _dir(settings)
    cert_path, key_path = d / "cert.pem", d / "key.pem"
    if cert_path.exists() and key_path.exists():
        cert_pem, key_pem = cert_path.read_bytes(), key_path.read_bytes()
    else:
        d.mkdir(parents=True, exist_ok=True)
        cert_pem, key_pem = new_certificate()
        _write(key_path, key_pem, 0o600)
        _write(cert_path, cert_pem, 0o644)
    return Identity(cert_pem, key_pem, check_pair(cert_pem, key_pem))


def replace(settings: Settings, cert_pem: bytes, key_pem: bytes) -> Identity:
    """Een ander certificaat (van een bestaande Syncthing) overnemen; het oude blijft als .oud."""
    raw = check_pair(cert_pem, key_pem)
    d = _dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    for name in ("cert.pem", "key.pem"):
        if (d / name).exists():
            os.replace(d / name, d / (name + ".oud"))
    _write(d / "key.pem", key_pem, 0o600)
    _write(d / "cert.pem", cert_pem, 0o644)
    return Identity(cert_pem, key_pem, raw)
