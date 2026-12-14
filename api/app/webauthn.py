"""Passkeys (WebAuthn Level 2), zelf geverifieerd met `cryptography` (BACKLOG punt 8).

Geen py_webauthn: alleen wat het platform nodig heeft.
- Registreren: attestation "none" (we vertrouwen het toestel niet op zijn merk, alleen op de
  sleutel), dus attStmt wordt niet gecontroleerd; wel het type, de challenge, de origin, de
  hash van de rp-id, User Present en de publieke sleutel (COSE: ES256, RS256 of EdDSA).
- Aanmelden: type, challenge, origin, rp-id-hash, User Present én User Verified (een passkey
  vervangt wachtwoord en tweede factor samen), de handtekening over authenticatorData ||
  SHA-256(clientDataJSON), en de teller (gaat hij achteruit, dan is de sleutel gekopieerd).

De challenge zit in een ondertekende `state` (HMAC met het JWT-geheim) die de browser
terugstuurt: zonder opslag op de server, dus ook goed in het cluster. Een gebruikte challenge
onthouden we tot hij verloopt, zodat dezelfde ondertekende state geen twee keer werkt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import struct
import threading
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

STATE_TTL = 300  # seconden
ES256, RS256, EDDSA = -7, -257, -8
ALGS = (ES256, EDDSA, RS256)  # in volgorde van voorkeur
FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40


class WebAuthnError(ValueError):
    """Iets klopt niet; de boodschap is voor de log, de gebruiker krijgt een vaste tekst."""


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64url(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (ValueError, TypeError) as exc:
        raise WebAuthnError("geen base64url") from exc


# --- CBOR (RFC 8949): alleen wat in attestationObject en een COSE-sleutel staat ---------------


def cbor_decode(data: bytes) -> Any:
    value, end = _cbor(data, 0, 0)
    if end != len(data):
        raise WebAuthnError("CBOR: rest na het einde")
    return value


def cbor_prefix(data: bytes, offset: int) -> tuple[Any, int]:
    """Eén CBOR-waarde vanaf offset, en waar hij ophoudt (de COSE-sleutel in authData)."""
    return _cbor(data, offset, 0)


def _cbor(data: bytes, i: int, depth: int) -> tuple[Any, int]:
    if depth > 16:
        raise WebAuthnError("CBOR: te diep")
    if i >= len(data):
        raise WebAuthnError("CBOR: te kort")
    head = data[i]
    major, info = head >> 5, head & 0x1F
    i += 1
    if info < 24:
        arg = info
    elif info in (24, 25, 26, 27):
        size = 1 << (info - 24)
        if i + size > len(data):
            raise WebAuthnError("CBOR: te kort")
        arg = int.from_bytes(data[i : i + size], "big")
        i += size
    else:
        raise WebAuthnError("CBOR: onbepaalde lengte niet ondersteund")
    if major == 0:
        return arg, i
    if major == 1:
        return -1 - arg, i
    if major in (2, 3):
        if i + arg > len(data):
            raise WebAuthnError("CBOR: te kort")
        raw = data[i : i + arg]
        return (bytes(raw) if major == 2 else raw.decode("utf-8")), i + arg
    if major == 4:
        out = []
        for _ in range(arg):
            item, i = _cbor(data, i, depth + 1)
            out.append(item)
        return out, i
    if major == 5:
        obj: dict[Any, Any] = {}
        for _ in range(arg):
            key, i = _cbor(data, i, depth + 1)
            obj[key], i = _cbor(data, i, depth + 1)
        return obj, i
    if major == 7 and info in (20, 21, 22):
        return {20: False, 21: True, 22: None}[info], i
    raise WebAuthnError(f"CBOR: type {major}/{info} niet ondersteund")


# --- COSE-sleutels ---------------------------------------------------------------------------


def cose_to_spki(cose: dict[int, Any]) -> tuple[int, bytes]:
    """(alg, de publieke sleutel als DER SubjectPublicKeyInfo)."""
    alg = cose.get(3)
    kty = cose.get(1)
    if alg == ES256 and kty == 2:
        if cose.get(-1) != 1:
            raise WebAuthnError("ES256 zonder P-256")
        x, y = cose.get(-2), cose.get(-3)
        if not isinstance(x, bytes) or not isinstance(y, bytes) or len(x) != 32 or len(y) != 32:
            raise WebAuthnError("ES256: x of y ongeldig")
        key = ec.EllipticCurvePublicNumbers(
            int.from_bytes(x, "big"), int.from_bytes(y, "big"), ec.SECP256R1()
        ).public_key()
    elif alg == RS256 and kty == 3:
        n, e = cose.get(-1), cose.get(-2)
        if not isinstance(n, bytes) or not isinstance(e, bytes) or len(n) < 256:
            raise WebAuthnError("RS256: sleutel ongeldig of te kort")
        key = rsa.RSAPublicNumbers(int.from_bytes(e, "big"), int.from_bytes(n, "big")).public_key()
    elif alg == EDDSA and kty == 1:
        if cose.get(-1) != 6 or not isinstance(cose.get(-2), bytes):
            raise WebAuthnError("EdDSA zonder Ed25519")
        key = ed25519.Ed25519PublicKey.from_public_bytes(cose[-2])
    else:
        raise WebAuthnError(f"algoritme {alg} niet ondersteund")
    der = key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return int(alg), der


def verify_signature(alg: int, spki: bytes, signature: bytes, signed: bytes) -> None:
    key = serialization.load_der_public_key(spki)
    try:
        if alg == ES256 and isinstance(key, ec.EllipticCurvePublicKey):
            key.verify(signature, signed, ec.ECDSA(hashes.SHA256()))
        elif alg == RS256 and isinstance(key, rsa.RSAPublicKey):
            key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
        elif alg == EDDSA and isinstance(key, ed25519.Ed25519PublicKey):
            key.verify(signature, signed)
        else:
            raise WebAuthnError("sleutel en algoritme passen niet")
    except InvalidSignature as exc:
        raise WebAuthnError("handtekening klopt niet") from exc


# --- authenticatorData -----------------------------------------------------------------------


@dataclass
class AuthData:
    rp_id_hash: bytes
    flags: int
    sign_count: int
    credential_id: bytes | None = None
    cose: dict[int, Any] | None = None


def parse_auth_data(data: bytes) -> AuthData:
    if len(data) < 37:
        raise WebAuthnError("authenticatorData te kort")
    rp_id_hash, flags = data[:32], data[32]
    (count,) = struct.unpack(">I", data[33:37])
    out = AuthData(rp_id_hash, flags, count)
    if flags & FLAG_AT:
        if len(data) < 55:
            raise WebAuthnError("attested credential data te kort")
        (length,) = struct.unpack(">H", data[53:55])
        if length > 1023 or len(data) < 55 + length:
            raise WebAuthnError("credential id ongeldig")
        out.credential_id = data[55 : 55 + length]
        cose, _end = cbor_prefix(data, 55 + length)
        if not isinstance(cose, dict):
            raise WebAuthnError("COSE-sleutel ongeldig")
        out.cose = cose
    return out


# --- De ondertekende state met de challenge --------------------------------------------------

_used: dict[str, float] = {}
_used_lock = threading.Lock()


def new_state(secret: str, purpose: str, user_id: str | None = None) -> tuple[str, str]:
    """(challenge in base64url, state voor de browser)."""
    challenge = b64url(secrets.token_bytes(32))
    body = {"c": challenge, "p": purpose, "u": user_id, "e": int(time.time()) + STATE_TTL}
    raw = b64url(json.dumps(body, separators=(",", ":")).encode())
    sig = b64url(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    return challenge, f"{raw}.{sig}"


def open_state(secret: str, state: str, purpose: str, user_id: str | None = None) -> str:
    """De challenge uit een state die wij maakten, voor dit doel, nog geldig en ongebruikt."""
    raw, _, sig = state.partition(".")
    good = b64url(hmac.new(secret.encode(), raw.encode(), hashlib.sha256).digest())
    if not sig or not hmac.compare_digest(sig, good):
        raise WebAuthnError("state niet van ons")
    try:
        body = json.loads(unb64url(raw))
    except ValueError as exc:
        raise WebAuthnError("state ongeldig") from exc
    now = time.time()
    if body.get("p") != purpose or body.get("u") != user_id or body.get("e", 0) < now:
        raise WebAuthnError("state verlopen of niet voor dit doel")
    challenge = str(body["c"])
    with _used_lock:
        for c, until in list(_used.items()):
            if until < now:
                del _used[c]
        if challenge in _used:
            raise WebAuthnError("state al gebruikt")
        _used[challenge] = body["e"]
    return challenge


# --- Controles --------------------------------------------------------------------------------


def check_client_data(raw: bytes, kind: str, challenge: str, rp_id: str) -> None:
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise WebAuthnError("clientDataJSON ongeldig") from exc
    if data.get("type") != kind:
        raise WebAuthnError("verkeerd type")
    if not hmac.compare_digest(str(data.get("challenge", "")), challenge):
        raise WebAuthnError("challenge klopt niet")
    origin = urlparse(str(data.get("origin", "")))
    if origin.hostname != rp_id:
        raise WebAuthnError("origin hoort niet bij deze server")
    if origin.scheme != "https" and rp_id != "localhost":
        raise WebAuthnError("alleen via https")
    if data.get("crossOrigin"):
        raise WebAuthnError("cross-origin niet toegestaan")


@dataclass
class NewCredential:
    credential_id: bytes
    alg: int
    public_key: bytes
    sign_count: int


def verify_registration(
    client_data: bytes, attestation_object: bytes, challenge: str, rp_id: str
) -> NewCredential:
    check_client_data(client_data, "webauthn.create", challenge, rp_id)
    att = cbor_decode(attestation_object)
    if not isinstance(att, dict) or not isinstance(att.get("authData"), bytes):
        raise WebAuthnError("attestationObject ongeldig")
    auth = parse_auth_data(att["authData"])
    if not hmac.compare_digest(auth.rp_id_hash, hashlib.sha256(rp_id.encode()).digest()):
        raise WebAuthnError("rp-id klopt niet")
    if not auth.flags & FLAG_UP:
        raise WebAuthnError("niet aanwezig (UP)")
    if not auth.flags & FLAG_UV:
        raise WebAuthnError("niet geverifieerd (UV)")
    if auth.credential_id is None or auth.cose is None:
        raise WebAuthnError("geen sleutel")
    alg, spki = cose_to_spki(auth.cose)
    return NewCredential(auth.credential_id, alg, spki, auth.sign_count)


def verify_assertion(
    *,
    client_data: bytes,
    authenticator_data: bytes,
    signature: bytes,
    challenge: str,
    rp_id: str,
    alg: int,
    public_key: bytes,
    stored_count: int,
) -> int:
    """De nieuwe teller als alles klopt."""
    check_client_data(client_data, "webauthn.get", challenge, rp_id)
    auth = parse_auth_data(authenticator_data)
    if not hmac.compare_digest(auth.rp_id_hash, hashlib.sha256(rp_id.encode()).digest()):
        raise WebAuthnError("rp-id klopt niet")
    if not auth.flags & FLAG_UP or not auth.flags & FLAG_UV:
        raise WebAuthnError("niet aanwezig of niet geverifieerd")
    verify_signature(
        alg, public_key, signature, authenticator_data + hashlib.sha256(client_data).digest()
    )
    if (auth.sign_count or stored_count) and auth.sign_count <= stored_count:
        raise WebAuthnError("teller ging niet vooruit: gekopieerde sleutel?")
    return auth.sign_count
