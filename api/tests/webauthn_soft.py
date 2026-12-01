"""Een passkey in software, voor de tests: maakt wat een browser met een authenticator zou sturen
(navigator.credentials.create en .get), met een echte ES256-sleutel."""

from __future__ import annotations

import hashlib
import json
import os
import struct
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from app.webauthn import b64url


def cbor(value: Any) -> bytes:
    def head(major: int, n: int) -> bytes:
        if n < 24:
            return bytes([major << 5 | n])
        for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * size):
                return bytes([major << 5 | info]) + n.to_bytes(size, "big")
        raise ValueError(n)

    if isinstance(value, bool):
        return bytes([0xF5 if value else 0xF4])
    if isinstance(value, int):
        return head(0, value) if value >= 0 else head(1, -1 - value)
    if isinstance(value, bytes):
        return head(2, len(value)) + value
    if isinstance(value, str):
        raw = value.encode()
        return head(3, len(raw)) + raw
    if isinstance(value, list):
        return head(4, len(value)) + b"".join(cbor(v) for v in value)
    if isinstance(value, dict):
        return head(5, len(value)) + b"".join(cbor(k) + cbor(v) for k, v in value.items())
    raise TypeError(type(value))


class SoftKey:
    def __init__(self, rp_id: str = "localhost", origin: str = "http://localhost"):
        self.rp_id, self.origin = rp_id, origin
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = os.urandom(16)
        self.count = 0
        self.user_handle: bytes | None = None

    def _client(self, kind: str, challenge: str, origin: str | None = None) -> bytes:
        data = {"type": kind, "challenge": challenge, "origin": origin or self.origin}
        return json.dumps(data).encode()

    def _auth(self, flags: int, extra: bytes = b"") -> bytes:
        rp = hashlib.sha256(self.rp_id.encode()).digest()
        return rp + bytes([flags]) + struct.pack(">I", self.count) + extra

    def create(self, challenge: str, *, flags: int = 0x45) -> dict[str, str]:
        nums = self.key.public_key().public_numbers()
        cose = {1: 2, 3: -7, -1: 1, -2: nums.x.to_bytes(32, "big"), -3: nums.y.to_bytes(32, "big")}
        attested = (
            bytes(16) + struct.pack(">H", len(self.credential_id)) + self.credential_id + cbor(cose)
        )
        att = {"fmt": "none", "attStmt": {}, "authData": self._auth(flags, attested)}
        return {
            "id": b64url(self.credential_id),
            "clientDataJSON": b64url(self._client("webauthn.create", challenge)),
            "attestationObject": b64url(cbor(att)),
        }

    def get(
        self, challenge: str, *, flags: int = 0x05, bump: int = 1, origin: str | None = None
    ) -> dict[str, str | None]:
        self.count += bump
        client = self._client("webauthn.get", challenge, origin)
        auth = self._auth(flags)
        sig = self.key.sign(auth + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {
            "id": b64url(self.credential_id),
            "clientDataJSON": b64url(client),
            "authenticatorData": b64url(auth),
            "signature": b64url(sig),
            "userHandle": b64url(self.user_handle) if self.user_handle else None,
        }
