"""Een eigen, kleine STUN/TURN-server voor Gesprekken (plugin gesprekken, docs/gesprekken.md).

Alleen de standaardbibliotheek van Python (geen coturn): genoeg voor WebRTC in de browser.

- STUN Binding (RFC 8489): "wat is mijn adres van buiten?"
- TURN (RFC 8656/5766) over UDP en TCP: Allocate, Refresh, CreatePermission, ChannelBind,
  Send/Data-indicaties en ChannelData. Het doorgeven (relay) gaat altijd over UDP.
- Inloggen met tijdelijke gegevens volgens de "TURN REST API" (zoals coturn's use-auth-secret):
  gebruikersnaam "<verloopt-unix-tijd>:<wie>", wachtwoord base64(HMAC-SHA1(TURN_SECRET,
  gebruikersnaam)). Het platform maakt ze per oproep (app/gesprekken.py, ice_servers), dus
  TURN_SECRET moet gelijk zijn aan de plugin-instelling "Geheim van de TURN-server".

Instellingen (omgeving):
    TURN_SECRET        verplicht
    TURN_REALM         standaard "platform"
    TURN_PORT          luisteren op UDP en TCP, standaard 3478
    TURN_LISTEN        standaard 0.0.0.0
    TURN_RELAY_IP      het adres van deze machine waarop de relay-poorten openstaan (verplicht)
    TURN_EXTERNAL_IP   wat de browsers als relay-adres krijgen als deze machine achter NAT staat
                       (je publieke IP, met de poorten doorgestuurd); leeg = TURN_RELAY_IP
    TURN_MIN_PORT/TURN_MAX_PORT   de relay-poorten (UDP), standaard 49160-49200
    TURN_MAX_ALLOCATIONS          standaard 200

Starten: python3 turn.py (of de container in compose.yaml).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
import socket
import struct
import time
from dataclasses import dataclass, field

log = logging.getLogger("turn")

MAGIC = 0x2112A442
MAGIC_BYTES = struct.pack("!I", MAGIC)

# Methoden en klassen
BINDING, ALLOCATE, REFRESH, SEND, DATA, CREATE_PERMISSION, CHANNEL_BIND = (
    0x001,
    0x003,
    0x004,
    0x006,
    0x007,
    0x008,
    0x009,
)
REQUEST, INDICATION, SUCCESS, ERROR = 0x000, 0x010, 0x100, 0x110

# Attributen
MAPPED_ADDRESS = 0x0001
USERNAME = 0x0006
MESSAGE_INTEGRITY = 0x0008
ERROR_CODE = 0x0009
UNKNOWN_ATTRIBUTES = 0x000A
CHANNEL_NUMBER = 0x000C
LIFETIME = 0x000D
XOR_PEER_ADDRESS = 0x0012
DATA_ATTR = 0x0013
REALM = 0x0014
NONCE = 0x0015
XOR_RELAYED_ADDRESS = 0x0016
REQUESTED_TRANSPORT = 0x0019
DONT_FRAGMENT = 0x001A
XOR_MAPPED_ADDRESS = 0x0020
RESERVATION_TOKEN = 0x0022
SOFTWARE = 0x8022
FINGERPRINT = 0x8028

DEFAULT_LIFETIME = 600
MAX_LIFETIME = 3600
PERMISSION_LIFETIME = 300
CHANNEL_LIFETIME = 600
NONCE_LIFETIME = 3600
SOFTWARE_NAME = b"platform-turn 1.0"


def method_of(msg_type: int) -> int:
    return (msg_type & 0x000F) | ((msg_type & 0x00E0) >> 1) | ((msg_type & 0x3E00) >> 2)


def class_of(msg_type: int) -> int:
    return msg_type & 0x0110


def msg_type(method: int, cls: int) -> int:
    return (method & 0x000F) | ((method & 0x0070) << 1) | ((method & 0x0F80) << 2) | cls


def pad4(n: int) -> int:
    return (n + 3) & ~3


@dataclass
class Message:
    method: int
    cls: int
    tid: bytes
    attrs: list[tuple[int, bytes]] = field(default_factory=list)
    raw: bytes = b""
    # Waar MESSAGE-INTEGRITY begint in raw (voor de controle), of -1
    mi_offset: int = -1

    def get(self, attr: int) -> bytes | None:
        for a, v in self.attrs:
            if a == attr:
                return v
        return None


def parse(data: bytes) -> Message | None:
    if len(data) < 20 or data[0] & 0xC0:
        return None
    t, length, magic = struct.unpack("!HHI", data[:8])
    if magic != MAGIC or length % 4 or len(data) < 20 + length:
        return None
    data = data[: 20 + length]
    msg = Message(method_of(t), class_of(t), data[8:20], raw=data)
    pos = 20
    while pos + 4 <= len(data):
        a, alen = struct.unpack("!HH", data[pos : pos + 4])
        value = data[pos + 4 : pos + 4 + alen]
        if len(value) != alen:
            return None
        if a == MESSAGE_INTEGRITY:
            msg.mi_offset = pos
        msg.attrs.append((a, value))
        pos += 4 + pad4(alen)
    return msg


def xor_address(addr: tuple[str, int], tid: bytes) -> bytes:
    ip = ipaddress.ip_address(addr[0])
    port = addr[1] ^ (MAGIC >> 16)
    if ip.version == 4:
        raw = int.from_bytes(ip.packed, "big") ^ MAGIC
        return struct.pack("!BBH", 0, 1, port) + raw.to_bytes(4, "big")
    key = MAGIC_BYTES + tid
    raw = bytes(a ^ b for a, b in zip(ip.packed, key, strict=True))
    return struct.pack("!BBH", 0, 2, port) + raw


def read_xor_address(value: bytes, tid: bytes) -> tuple[str, int] | None:
    if len(value) < 8:
        return None
    family, port = value[1], struct.unpack("!H", value[2:4])[0] ^ (MAGIC >> 16)
    if family == 1:
        raw = int.from_bytes(value[4:8], "big") ^ MAGIC
        return str(ipaddress.IPv4Address(raw)), port
    if family == 2 and len(value) >= 20:
        key = MAGIC_BYTES + tid
        raw = bytes(a ^ b for a, b in zip(value[4:20], key, strict=True))
        return str(ipaddress.IPv6Address(raw)), port
    return None


def encode(
    method: int,
    cls: int,
    tid: bytes,
    attrs: list[tuple[int, bytes]],
    key: bytes | None = None,
) -> bytes:
    """Een STUN-bericht, met MESSAGE-INTEGRITY (als key) en altijd FINGERPRINT."""
    body = b""
    for a, v in attrs:
        body += struct.pack("!HH", a, len(v)) + v + b"\0" * (pad4(len(v)) - len(v))
    t = msg_type(method, cls)
    if key is not None:
        head = struct.pack("!HHI", t, len(body) + 24, MAGIC) + tid
        mac = hmac.new(key, head + body, hashlib.sha1).digest()
        body += struct.pack("!HH", MESSAGE_INTEGRITY, 20) + mac
    head = struct.pack("!HHI", t, len(body) + 8, MAGIC) + tid
    crc = (binascii.crc32(head + body) ^ 0x5354554E) & 0xFFFFFFFF
    body += struct.pack("!HHI", FINGERPRINT, 4, crc)
    return struct.pack("!HHI", t, len(body), MAGIC) + tid + body


def integrity_ok(msg: Message, key: bytes) -> bool:
    if msg.mi_offset < 0:
        return False
    given = msg.raw[msg.mi_offset + 4 : msg.mi_offset + 24]
    head = bytearray(msg.raw[:20])
    struct.pack_into("!H", head, 2, msg.mi_offset - 20 + 24)
    mac = hmac.new(key, bytes(head) + msg.raw[20 : msg.mi_offset], hashlib.sha1).digest()
    return hmac.compare_digest(mac, given)


def error_attr(code: int, reason: str) -> tuple[int, bytes]:
    return ERROR_CODE, struct.pack("!HBB", 0, code // 100, code % 100) + reason.encode()


@dataclass
class Config:
    secret: str
    realm: str = "platform"
    port: int = 3478
    listen: str = "0.0.0.0"
    relay_ip: str = "127.0.0.1"
    external_ip: str = ""
    min_port: int = 49160
    max_port: int = 49200
    max_allocations: int = 200

    @classmethod
    def from_env(cls) -> Config:
        secret = os.environ.get("TURN_SECRET", "")
        if not secret:
            raise SystemExit("TURN_SECRET ontbreekt")
        relay = os.environ.get("TURN_RELAY_IP", "")
        if not relay:
            raise SystemExit("TURN_RELAY_IP ontbreekt (het IP van deze machine)")
        return cls(
            secret=secret,
            realm=os.environ.get("TURN_REALM", "platform"),
            port=int(os.environ.get("TURN_PORT", "3478")),
            listen=os.environ.get("TURN_LISTEN", "0.0.0.0"),
            relay_ip=relay,
            external_ip=os.environ.get("TURN_EXTERNAL_IP", ""),
            min_port=int(os.environ.get("TURN_MIN_PORT", "49160")),
            max_port=int(os.environ.get("TURN_MAX_PORT", "49200")),
            max_allocations=int(os.environ.get("TURN_MAX_ALLOCATIONS", "200")),
        )

    @property
    def advertised(self) -> str:
        return self.external_ip or self.relay_ip


class Client:
    """Hoe een antwoord terug naar de client gaat: UDP (een adres) of TCP (een stroom)."""

    def __init__(self, addr: tuple[str, int], udp=None, writer: asyncio.StreamWriter | None = None):
        self.addr = addr
        self.udp = udp
        self.writer = writer

    @property
    def key(self) -> tuple:
        return ("tcp" if self.writer else "udp", self.addr[0], self.addr[1], id(self.writer))

    def send(self, data: bytes) -> None:
        if self.writer is not None:
            if not self.writer.is_closing():
                self.writer.write(data + b"\0" * (pad4(len(data)) - len(data)))
        elif self.udp is not None:
            self.udp.sendto(data, self.addr)


class Relay(asyncio.DatagramProtocol):
    def __init__(self, alloc: Allocation):
        self.alloc = alloc
        self.transport: asyncio.DatagramTransport | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        self.alloc.from_peer(data, (addr[0], addr[1]))


@dataclass
class Allocation:
    server: Server
    client: Client
    username: str
    key: bytes
    expires: float
    relay: Relay | None = None
    port: int = 0
    permissions: dict[str, float] = field(default_factory=dict)  # peer-IP -> verloopt
    channels: dict[int, tuple[str, int]] = field(default_factory=dict)
    channel_of: dict[tuple[str, int], int] = field(default_factory=dict)
    channel_expires: dict[int, float] = field(default_factory=dict)

    def from_peer(self, data: bytes, addr: tuple[str, int]) -> None:
        if self.permissions.get(addr[0], 0) < time.monotonic():
            return
        ch = self.channel_of.get(addr)
        if ch is not None and self.channel_expires.get(ch, 0) >= time.monotonic():
            self.client.send(struct.pack("!HH", ch, len(data)) + data)
            return
        tid = secrets.token_bytes(12)
        self.client.send(
            encode(
                DATA,
                INDICATION,
                tid,
                [(XOR_PEER_ADDRESS, xor_address(addr, tid)), (DATA_ATTR, data)],
            )
        )

    def to_peer(self, data: bytes, addr: tuple[str, int]) -> None:
        if (
            self.relay
            and self.relay.transport
            and self.permissions.get(addr[0], 0) >= time.monotonic()
        ):
            self.relay.transport.sendto(data, addr)

    def close(self) -> None:
        if self.relay and self.relay.transport:
            self.relay.transport.close()


class Server:
    def __init__(self, config: Config):
        self.config = config
        self.allocations: dict[tuple, Allocation] = {}
        self.nonce_key = secrets.token_bytes(16)
        self.udp: asyncio.DatagramTransport | None = None
        self.ports_in_use: set[int] = set()

    # --- inloggen ---------------------------------------------------------------------------

    def nonce(self) -> bytes:
        stamp = str(int(time.time()))
        mac = hmac.new(self.nonce_key, stamp.encode(), hashlib.sha256).hexdigest()[:16]
        return f"{stamp}-{mac}".encode()

    def nonce_ok(self, nonce: bytes) -> bool:
        try:
            stamp, mac = nonce.decode().split("-", 1)
            good = hmac.new(self.nonce_key, stamp.encode(), hashlib.sha256).hexdigest()[:16]
            return hmac.compare_digest(good, mac) and time.time() - int(stamp) < NONCE_LIFETIME
        except (ValueError, UnicodeDecodeError):
            return False

    def password(self, username: str) -> str:
        mac = hmac.new(self.config.secret.encode(), username.encode(), hashlib.sha1).digest()
        return base64.b64encode(mac).decode()

    def long_term_key(self, username: str) -> bytes:
        raw = f"{username}:{self.config.realm}:{self.password(username)}"
        return hashlib.md5(raw.encode()).digest()  # noqa: S324 - zo wil de standaard het

    def authenticate(self, msg: Message, client: Client) -> bytes | None:
        """De sleutel als het verzoek klopt; anders is er al een fout teruggestuurd."""
        username = msg.get(USERNAME)
        nonce = msg.get(NONCE)
        if username is None or nonce is None or msg.mi_offset < 0:
            self.reply_error(msg, client, 401, "Unauthorized")
            return None
        if not self.nonce_ok(nonce):
            self.reply_error(msg, client, 438, "Stale Nonce")
            return None
        name = username.decode(errors="replace")
        try:
            expires = int(name.split(":", 1)[0])
        except ValueError:
            expires = 0
        key = self.long_term_key(name)
        if expires < time.time() or not integrity_ok(msg, key):
            self.reply_error(msg, client, 401, "Unauthorized")
            return None
        return key

    def reply_error(
        self, msg: Message, client: Client, code: int, reason: str, key: bytes | None = None
    ) -> None:
        attrs = [error_attr(code, reason)]
        if code in (401, 438):
            attrs += [(REALM, self.config.realm.encode()), (NONCE, self.nonce())]
        attrs.append((SOFTWARE, SOFTWARE_NAME))
        client.send(encode(msg.method, ERROR, msg.tid, attrs, key))

    # --- berichten --------------------------------------------------------------------------

    def handle(self, data: bytes, client: Client) -> None:
        if not data:
            return
        if 0x40 <= data[0] <= 0x7F:  # ChannelData
            if len(data) < 4:
                return
            ch, length = struct.unpack("!HH", data[:4])
            alloc = self.allocations.get(client.key)
            if alloc is None:
                return
            peer = alloc.channels.get(ch)
            if peer and alloc.channel_expires.get(ch, 0) >= time.monotonic():
                alloc.to_peer(data[4 : 4 + length], peer)
            return
        msg = parse(data)
        if msg is None:
            return
        if msg.cls == INDICATION:
            if msg.method == SEND:
                alloc = self.allocations.get(client.key)
                peer = read_xor_address(msg.get(XOR_PEER_ADDRESS) or b"", msg.tid)
                payload = msg.get(DATA_ATTR)
                if alloc and peer and payload is not None:
                    alloc.to_peer(payload, peer)
            return
        if msg.cls != REQUEST:
            return
        if msg.method == BINDING:
            client.send(
                encode(
                    BINDING,
                    SUCCESS,
                    msg.tid,
                    [
                        (XOR_MAPPED_ADDRESS, xor_address(client.addr, msg.tid)),
                        (SOFTWARE, SOFTWARE_NAME),
                    ],
                )
            )
            return
        if msg.method not in (ALLOCATE, REFRESH, CREATE_PERMISSION, CHANNEL_BIND):
            self.reply_error(msg, client, 400, "Bad Request")
            return
        key = self.authenticate(msg, client)
        if key is None:
            return
        if msg.method == ALLOCATE:
            asyncio.get_running_loop().create_task(self.allocate(msg, client, key))
        elif msg.method == REFRESH:
            self.refresh(msg, client, key)
        elif msg.method == CREATE_PERMISSION:
            self.create_permission(msg, client, key)
        else:
            self.channel_bind(msg, client, key)

    def peer_allowed(self, ip: str) -> bool:
        """Niet doorgeven naar de eigen machine of naar rare adressen, behalve naar onze eigen
        relay-adressen (twee browsers die allebei via deze server gaan)."""
        if ip in (self.config.relay_ip, self.config.advertised):
            return True
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return not (
            addr.is_loopback or addr.is_unspecified or addr.is_multicast or addr.is_link_local
        )

    async def allocate(self, msg: Message, client: Client, key: bytes) -> None:
        existing = self.allocations.get(client.key)
        if existing is not None:
            # Dezelfde transactie opnieuw (verloren antwoord): hetzelfde antwoord
            self.reply_error(msg, client, 437, "Allocation Mismatch", key)
            return
        transport = msg.get(REQUESTED_TRANSPORT)
        if transport is None or transport[0] != 17:
            self.reply_error(msg, client, 442, "Unsupported Transport Protocol", key)
            return
        if msg.get(RESERVATION_TOKEN) is not None:
            self.reply_error(msg, client, 508, "Insufficient Capacity", key)
            return
        if len(self.allocations) >= self.config.max_allocations:
            self.reply_error(msg, client, 486, "Allocation Quota Reached", key)
            return
        lifetime = self.lifetime(msg)
        username = (msg.get(USERNAME) or b"").decode(errors="replace")
        alloc = Allocation(self, client, username, key, time.monotonic() + lifetime)
        loop = asyncio.get_running_loop()
        ports = [
            p
            for p in range(self.config.min_port, self.config.max_port + 1)
            if p not in self.ports_in_use
        ]
        secrets.SystemRandom().shuffle(ports)
        for port in ports:
            try:
                _, relay = await loop.create_datagram_endpoint(
                    lambda: Relay(alloc), local_addr=(self.config.relay_ip, port)
                )
            except OSError:
                continue
            alloc.relay, alloc.port = relay, port
            break
        if alloc.relay is None:
            self.reply_error(msg, client, 508, "Insufficient Capacity", key)
            return
        self.ports_in_use.add(alloc.port)
        self.allocations[client.key] = alloc
        log.info(
            "allocatie %s:%s voor %s via %s",
            self.config.advertised,
            alloc.port,
            username,
            client.key[0],
        )
        client.send(
            encode(
                ALLOCATE,
                SUCCESS,
                msg.tid,
                [
                    (
                        XOR_RELAYED_ADDRESS,
                        xor_address((self.config.advertised, alloc.port), msg.tid),
                    ),
                    (XOR_MAPPED_ADDRESS, xor_address(client.addr, msg.tid)),
                    (LIFETIME, struct.pack("!I", lifetime)),
                    (SOFTWARE, SOFTWARE_NAME),
                ],
                key,
            )
        )

    def lifetime(self, msg: Message) -> int:
        asked = msg.get(LIFETIME)
        if asked is None or len(asked) != 4:
            return DEFAULT_LIFETIME
        return min(struct.unpack("!I", asked)[0], MAX_LIFETIME)

    def own(self, msg: Message, client: Client, key: bytes) -> Allocation | None:
        alloc = self.allocations.get(client.key)
        if alloc is None or alloc.key != key:
            self.reply_error(msg, client, 437, "Allocation Mismatch", key)
            return None
        return alloc

    def refresh(self, msg: Message, client: Client, key: bytes) -> None:
        alloc = self.own(msg, client, key)
        if alloc is None:
            return
        lifetime = self.lifetime(msg)
        if lifetime == 0:
            self.drop(client.key)
        else:
            alloc.expires = time.monotonic() + lifetime
        client.send(
            encode(REFRESH, SUCCESS, msg.tid, [(LIFETIME, struct.pack("!I", lifetime))], key)
        )

    def create_permission(self, msg: Message, client: Client, key: bytes) -> None:
        alloc = self.own(msg, client, key)
        if alloc is None:
            return
        peers = [read_xor_address(v, msg.tid) for a, v in msg.attrs if a == XOR_PEER_ADDRESS]
        if not peers or any(p is None for p in peers):
            self.reply_error(msg, client, 400, "Bad Request", key)
            return
        if not all(self.peer_allowed(p[0]) for p in peers if p):
            self.reply_error(msg, client, 403, "Forbidden", key)
            return
        until = time.monotonic() + PERMISSION_LIFETIME
        for p in peers:
            if p:
                alloc.permissions[p[0]] = until
        client.send(encode(CREATE_PERMISSION, SUCCESS, msg.tid, [], key))

    def channel_bind(self, msg: Message, client: Client, key: bytes) -> None:
        alloc = self.own(msg, client, key)
        if alloc is None:
            return
        raw = msg.get(CHANNEL_NUMBER)
        peer = read_xor_address(msg.get(XOR_PEER_ADDRESS) or b"", msg.tid)
        if raw is None or len(raw) < 2 or peer is None:
            self.reply_error(msg, client, 400, "Bad Request", key)
            return
        ch = struct.unpack("!H", raw[:2])[0]
        if not 0x4000 <= ch <= 0x7FFF or not self.peer_allowed(peer[0]):
            self.reply_error(msg, client, 400, "Bad Request", key)
            return
        bound = alloc.channels.get(ch)
        if (bound is not None and bound != peer) or alloc.channel_of.get(peer, ch) != ch:
            self.reply_error(msg, client, 400, "Bad Request", key)
            return
        alloc.channels[ch] = peer
        alloc.channel_of[peer] = ch
        alloc.channel_expires[ch] = time.monotonic() + CHANNEL_LIFETIME
        alloc.permissions[peer[0]] = time.monotonic() + PERMISSION_LIFETIME
        client.send(encode(CHANNEL_BIND, SUCCESS, msg.tid, [], key))

    def drop(self, client_key: tuple) -> None:
        alloc = self.allocations.pop(client_key, None)
        if alloc is not None:
            alloc.close()
            self.ports_in_use.discard(alloc.port)

    def drop_client(self, client: Client) -> None:
        self.drop(client.key)

    async def sweep(self) -> None:
        while True:
            await asyncio.sleep(10)
            now = time.monotonic()
            for k, alloc in list(self.allocations.items()):
                if alloc.expires < now:
                    self.drop(k)


class UdpListener(asyncio.DatagramProtocol):
    def __init__(self, server: Server):
        self.server = server

    def connection_made(self, transport) -> None:
        self.transport = transport
        self.server.udp = transport

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            self.server.handle(data, Client((addr[0], addr[1]), udp=self.transport))
        except Exception:  # noqa: BLE001 - één slecht pakket stopt de server nooit
            log.exception("udp-pakket van %s", addr)


async def tcp_client(
    server: Server, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> None:
    peer = writer.get_extra_info("peername")
    client = Client((peer[0], peer[1]), writer=writer)
    try:
        while True:
            head = await reader.readexactly(4)
            if 0x40 <= head[0] <= 0x7F:
                length = struct.unpack("!H", head[2:4])[0]
                body = await reader.readexactly(pad4(length))
                server.handle(head + body[:length], client)
            else:
                rest = await reader.readexactly(16)
                length = struct.unpack("!H", head[2:4])[0]
                body = await reader.readexactly(length)
                server.handle(head + rest + body, client)
            await writer.drain()
    except (asyncio.IncompleteReadError, ConnectionError):
        pass
    except Exception:  # noqa: BLE001
        log.exception("tcp-client %s", peer)
    finally:
        server.drop_client(client)
        writer.close()


async def main() -> None:
    logging.basicConfig(level=os.environ.get("TURN_LOG", "INFO"), format="%(asctime)s %(message)s")
    config = Config.from_env()
    server = Server(config)
    loop = asyncio.get_running_loop()
    await loop.create_datagram_endpoint(
        lambda: UdpListener(server), local_addr=(config.listen, config.port), family=socket.AF_INET
    )
    tcp = await asyncio.start_server(
        lambda r, w: tcp_client(server, r, w), config.listen, config.port
    )
    log.info(
        "TURN luistert op %s:%s (udp+tcp), relay %s (adverteert %s) poorten %s-%s",
        config.listen,
        config.port,
        config.relay_ip,
        config.advertised,
        config.min_port,
        config.max_port,
    )
    async with tcp:
        await asyncio.gather(tcp.serve_forever(), server.sweep())


if __name__ == "__main__":
    asyncio.run(main())
