"""Eén BEP-verbinding met een ander apparaat: TLS, Hello, berichten heen en weer, en blokken
vragen met meerdere verzoeken tegelijk (docs/synchroniseren.md)."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
import struct
import time
from collections.abc import Awaitable, Callable

from app.sync import lz4, proto
from app.sync.ident import Identity, format_id, id_of_der
from app.sync.tls import Buffered, TlsError, TlsStream, context

log = logging.getLogger("platform.sync")

CLIENT_NAME = "platform"
CLIENT_VERSION = "v1.27.0"
MAX_MESSAGE = 500 * 1024 * 1024
PING_S = 90.0
TIMEOUT_S = 300.0
REQUEST_TIMEOUT_S = 120.0


class ConnError(Exception):
    pass


class Connection:
    def __init__(
        self, tls: TlsStream, peer: bytes, hello: proto.Hello, address: str, inbound: bool
    ) -> None:
        self.tls = tls
        self.reader = Buffered(tls)
        self.peer = peer
        self.peer_id = format_id(peer)
        self.hello = hello
        self.address = address
        self.inbound = inbound
        self.started = time.time()
        self.last_recv = time.monotonic()
        self.last_send = time.monotonic()
        self.bytes_in = 0
        self.bytes_out = 0
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[proto.Response]] = {}
        self.closed = asyncio.Event()
        self.close_reason = ""
        # Wat we van de andere kant al stuurden, per map (volgnummer van onze index)
        self.sent_seq: dict[str, int] = {}
        self.remote_config: proto.ClusterConfig | None = None
        self.config_seen = asyncio.Event()

    # -- versturen ------------------------------------------------------------------------------

    async def send(self, kind: int, body: bytes) -> None:
        header = proto.Header(kind, proto.NONE).encode()
        frame = struct.pack(">H", len(header)) + header + struct.pack(">I", len(body)) + body
        try:
            await self.tls.write(frame)
        except (TlsError, OSError, ConnectionError) as e:
            await self.close(f"schrijven: {type(e).__name__}")
            raise ConnError("schrijven") from None
        self.bytes_out += len(frame)
        self.last_send = time.monotonic()

    async def request(
        self, folder: str, name: str, offset: int, size: int, hash: bytes, block_no: int = 0
    ) -> bytes:
        rid = next(self._ids) & 0x7FFFFFFF
        fut: asyncio.Future[proto.Response] = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            msg = proto.Request(rid, folder, name, offset, size, hash, block_no=block_no)
            await self.send(proto.REQUEST, msg.encode())
            resp = await asyncio.wait_for(fut, REQUEST_TIMEOUT_S)
        finally:
            self._pending.pop(rid, None)
        if resp.code != proto.NO_ERROR:
            raise ConnError(f"antwoord {resp.code}")
        return resp.data

    # -- ontvangen ------------------------------------------------------------------------------

    async def _read_message(self) -> tuple[int, bytes]:
        n = struct.unpack(">H", await self.reader.readexactly(2))[0]
        header = proto.Header.decode(await self.reader.readexactly(n))
        size = struct.unpack(">I", await self.reader.readexactly(4))[0]
        if size > MAX_MESSAGE:
            raise ConnError("bericht te groot")
        body = await self.reader.readexactly(size)
        self.bytes_in += 6 + n + size
        self.last_recv = time.monotonic()
        if header.compression == proto.LZ4:
            if len(body) < 4:
                raise ConnError("lz4")
            full = struct.unpack(">I", body[:4])[0]
            if full > MAX_MESSAGE:
                raise ConnError("bericht te groot")
            body = lz4.decompress(body[4:], full)
        return header.type, body

    async def run(self, handle: Callable[[Connection, int, bytes], Awaitable[None]]) -> None:
        """Berichten lezen tot de verbinding dicht gaat; antwoorden op verzoeken gaan naar wie
        erop wacht, de rest naar handle (in volgorde)."""
        pinger = asyncio.create_task(self._pinger())
        try:
            while True:
                kind, body = await self._read_message()
                if kind == proto.RESPONSE:
                    resp = proto.Response.decode(body)
                    fut = self._pending.get(resp.id)
                    if fut is not None and not fut.done():
                        fut.set_result(resp)
                    continue
                if kind == proto.PING:
                    continue
                if kind == proto.CLOSE:
                    self.close_reason = proto.Close.decode(body).reason or "gesloten"
                    break
                await handle(self, kind, body)
        except (asyncio.IncompleteReadError, ConnectionError, OSError, TlsError) as e:
            self.close_reason = self.close_reason or f"verbinding weg ({type(e).__name__})"
        except (ConnError, proto.ProtoError, lz4.Lz4Error) as e:
            self.close_reason = f"protocolfout: {e}"
        finally:
            pinger.cancel()
            await self.close(self.close_reason)

    async def _pinger(self) -> None:
        while True:
            await asyncio.sleep(10)
            now = time.monotonic()
            if now - self.last_recv > TIMEOUT_S:
                await self.close("geen antwoord meer")
                return
            if now - self.last_send > PING_S:
                with contextlib.suppress(ConnError):
                    await self.send(proto.PING, b"")

    async def close(self, reason: str = "") -> None:
        if self.closed.is_set():
            return
        self.close_reason = self.close_reason or reason
        self.closed.set()
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(ConnError("verbinding dicht"))
        await self.tls.close()


async def _hello(tls: TlsStream, reader: Buffered, mine: proto.Hello) -> proto.Hello:
    body = mine.encode()
    await tls.write(struct.pack(">IH", proto.HELLO_MAGIC, len(body)) + body)
    magic = struct.unpack(">I", await reader.readexactly(4))[0]
    if magic != proto.HELLO_MAGIC:
        raise ConnError("geen Syncthing (magic)")
    n = struct.unpack(">H", await reader.readexactly(2))[0]
    if n > 32767:
        raise ConnError("hello te groot")
    return proto.Hello.decode(await reader.readexactly(n))


async def establish(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    identity: Identity,
    device_name: str,
    inbound: bool,
    address: str,
) -> Connection:
    """TLS en Hello. Het apparaat-ID van de andere kant staat daarna in .peer."""
    tls = TlsStream(reader, writer, context(identity, server=inbound), server=inbound)
    try:
        der = await tls.handshake()
        buffered = Buffered(tls)
        mine = proto.Hello(device_name, CLIENT_NAME, CLIENT_VERSION)
        hello = await asyncio.wait_for(_hello(tls, buffered, mine), 20)
    except (TlsError, ConnError, OSError, TimeoutError, asyncio.IncompleteReadError) as e:
        await tls.close()
        raise ConnError(f"handdruk: {type(e).__name__} {e}") from None
    conn = Connection(tls, id_of_der(der), hello, address, inbound)
    conn.reader = buffered
    return conn
