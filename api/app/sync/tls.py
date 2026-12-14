"""TLS voor BEP met wederzijdse certificaten die niemand ondertekende (zoals Syncthing): het
apparaat-ID ís de vingerafdruk van het certificaat. De `ssl`-module van Python kan geen
clientcertificaat aannemen zonder het te laten controleren door een CA; pyOpenSSL wel (een
verify-callback). Daarom pyOpenSSL met geheugen-BIO's op een asyncio-verbinding.
"""

from __future__ import annotations

import asyncio

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from OpenSSL import SSL

from app.sync.ident import Identity

ALPN = b"bep/1.0"
READ = 256 * 1024


class TlsError(Exception):
    pass


def _accept_any(_conn, _cert, _errno, _depth, _ok) -> bool:
    # Het ID controleren we zelf na de handdruk (de vingerafdruk tegen de bekende apparaten)
    return True


def context(identity: Identity, server: bool) -> SSL.Context:
    ctx = SSL.Context(SSL.TLS_SERVER_METHOD if server else SSL.TLS_CLIENT_METHOD)
    ctx.set_min_proto_version(SSL.TLS1_2_VERSION)
    ctx.use_certificate(x509.load_pem_x509_certificate(identity.cert_pem))
    ctx.use_privatekey(serialization.load_pem_private_key(identity.key_pem, password=None))
    ctx.check_privatekey()
    ctx.set_verify(SSL.VERIFY_PEER | SSL.VERIFY_FAIL_IF_NO_PEER_CERT, _accept_any)
    if server:
        ctx.set_alpn_select_callback(
            lambda _c, protos: ALPN if ALPN in protos else SSL.NO_OVERLAPPING_PROTOCOLS
        )
    else:
        ctx.set_alpn_protos([ALPN])
    ctx.set_options(SSL.OP_NO_COMPRESSION | SSL.OP_NO_RENEGOTIATION)
    return ctx


class TlsStream:
    """TLS bovenop een asyncio-stream, met pyOpenSSL in geheugen-modus."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        ctx: SSL.Context,
        server: bool,
    ) -> None:
        self.reader, self.writer = reader, writer
        self.conn = SSL.Connection(ctx, None)
        if server:
            self.conn.set_accept_state()
        else:
            self.conn.set_connect_state()
        self._wlock = asyncio.Lock()
        self.closed = False

    async def _flush(self) -> None:
        out = bytearray()
        while True:
            try:
                chunk = self.conn.bio_read(READ)
            except SSL.WantReadError:
                break
            if not chunk:
                break
            out += chunk
        if out:
            self.writer.write(bytes(out))
            await self.writer.drain()

    async def _fill(self) -> None:
        data = await self.reader.read(READ)
        if not data:
            raise TlsError("verbinding dicht")
        self.conn.bio_write(data)

    async def handshake(self, seconds: float = 20.0) -> bytes:
        """De handdruk; geeft het certificaat van de andere kant (DER)."""

        async def run() -> None:
            while True:
                try:
                    self.conn.do_handshake()
                    break
                except SSL.WantReadError:
                    await self._flush()
                    await self._fill()
                except SSL.Error as e:
                    raise TlsError(str(e)) from None
            await self._flush()

        await asyncio.wait_for(run(), seconds)
        cert = self.conn.get_peer_certificate(as_cryptography=True)
        if cert is None:
            raise TlsError("geen certificaat")
        return cert.public_bytes(serialization.Encoding.DER)

    async def read(self) -> bytes:
        """Wat er nu te lezen is (b"" = dicht)."""
        while True:
            try:
                return self.conn.recv(READ)
            except SSL.WantReadError:
                async with self._wlock:
                    await self._flush()
                try:
                    await self._fill()
                except TlsError:
                    return b""
            except SSL.ZeroReturnError:
                return b""
            except SSL.SysCallError:
                return b""
            except SSL.Error as e:
                raise TlsError(str(e)) from None

    async def write(self, data: bytes) -> None:
        async with self._wlock:
            view = memoryview(data)
            while view:
                try:
                    n = self.conn.send(bytes(view[:READ]))
                except SSL.WantReadError:
                    await self._flush()
                    continue
                except SSL.Error as e:
                    raise TlsError(str(e)) from None
                view = view[n:]
                await self._flush()

    async def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self.conn.shutdown()
            async with self._wlock:
                await self._flush()
        except Exception:  # noqa: BLE001 - weg is weg
            pass
        self.writer.close()
        try:
            await asyncio.wait_for(self.writer.wait_closed(), 3)
        except Exception:  # noqa: BLE001
            pass


class Buffered:
    """readexactly bovenop TlsStream."""

    def __init__(self, tls: TlsStream) -> None:
        self.tls = tls
        self.buf = bytearray()

    async def readexactly(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = await self.tls.read()
            if not chunk:
                raise asyncio.IncompleteReadError(bytes(self.buf), n)
            self.buf += chunk
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out
