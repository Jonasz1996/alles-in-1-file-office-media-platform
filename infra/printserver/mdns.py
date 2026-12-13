"""mDNS/DNS-SD voor de printserver van het platform (eigen code, alleen de standaardbibliotheek).

1. Aankondigen: de printers uit announce.json (geschreven door het platform, naast de socket van
   CUPS) als IPP-printers in het netwerk, met de sleutels die AirPrint (iPhone, iPad, Mac),
   Mopria (Android) en IPP Everywhere (Windows, Linux) verwachten. De poort is die van de voordeur
   van het platform (631), niet die van CUPS: zo gelden de rechten per printer.
2. Zoeken: als het platform browse.request schrijft, 3 s vragen naar printers in het netwerk
   (IPP, IPPS, raw 9100, LPD) en het resultaat in discovered.json zetten (Beheer → Printers →
   Zoeken in het netwerk).

Geen avahi en geen D-Bus in de container. Eén socket op UDP 5353 (gedeeld met andere
responders op deze machine via SO_REUSEPORT), multicast 224.0.0.251.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import select
import socket
import struct
import sys
import time
from pathlib import Path

GROUP, PORT = "224.0.0.251", 5353
PTR, TXT, SRV, A, ANY = 12, 16, 33, 1, 255
IN, FLUSH, QU = 1, 0x8000, 0x8000
HOST_TTL, OTHER_TTL = 120, 4500
DIR = Path(os.environ.get("PLATFORM_DIR", "/run/cups/platform"))
SKIP_IFACES = ("lo", "docker", "br-", "veth", "virbr", "cni", "flannel", "tun", "wg")


def log(*parts: object) -> None:
    print("mdns:", *parts, file=sys.stderr, flush=True)


# -- DNS-berichten -------------------------------------------------------------------------------


def encode_name(name: str) -> bytes:
    out = bytearray()
    for label in name.rstrip(".").split("."):
        raw = label.encode()[:63]
        out += bytes([len(raw)]) + raw
    return bytes(out) + b"\0"


def decode_name(data: bytes, pos: int) -> tuple[str, int]:
    labels: list[str] = []
    end = None
    jumps = 0
    while True:
        if pos >= len(data):
            raise ValueError("naam buiten het bericht")
        n = data[pos]
        if n & 0xC0 == 0xC0:
            if pos + 1 >= len(data) or jumps > 20:
                raise ValueError("pointer")
            if end is None:
                end = pos + 2
            pos = ((n & 0x3F) << 8) | data[pos + 1]
            jumps += 1
            continue
        pos += 1
        if n == 0:
            break
        labels.append(data[pos : pos + n].decode("utf-8", "replace"))
        pos += n
    return ".".join(labels), end if end is not None else pos


class Record:
    __slots__ = ("name", "rtype", "ttl", "rdata", "unique")

    def __init__(self, name: str, rtype: int, ttl: int, rdata: bytes, unique: bool) -> None:
        self.name, self.rtype, self.ttl, self.rdata, self.unique = name, rtype, ttl, rdata, unique

    def encode(self, ttl: int | None = None) -> bytes:
        cls = IN | (FLUSH if self.unique else 0)
        t = self.ttl if ttl is None else ttl
        return (encode_name(self.name) + struct.pack(">HHIH", self.rtype, cls, t, len(self.rdata))
                + self.rdata)  # fmt: skip


def ptr(name: str, target: str) -> Record:
    return Record(name, PTR, OTHER_TTL, encode_name(target), False)


def srv(name: str, port: int, host: str) -> Record:
    return Record(name, SRV, HOST_TTL, struct.pack(">HHH", 0, 0, port) + encode_name(host), True)


def txt(name: str, items: list[tuple[str, str]]) -> Record:
    out = bytearray()
    for key, value in items:
        raw = f"{key}={value}".encode()[:255]
        out += bytes([len(raw)]) + raw
    return Record(name, TXT, OTHER_TTL, bytes(out) or b"\0", True)


def a(name: str, address: str) -> Record:
    return Record(name, A, HOST_TTL, socket.inet_aton(address), True)


def message(answers: list[bytes], additional: list[bytes], ident: int = 0,
            questions: bytes = b"", qcount: int = 0) -> bytes:  # fmt: skip
    return struct.pack(">HHHHHH", ident, 0x8400, qcount, len(answers), 0,
                       len(additional)) + questions + b"".join(answers) + b"".join(additional)  # fmt: skip


def parse(data: bytes):
    """(id, flags, vragen [(naam, type, klasse)], records [(naam, type, klasse, ttl, rdata,
    rdata-positie)])."""
    ident, flags, qd, an, ns, ar = struct.unpack_from(">HHHHHH", data, 0)
    pos = 12
    questions = []
    for _ in range(qd):
        name, pos = decode_name(data, pos)
        qtype, qclass = struct.unpack_from(">HH", data, pos)
        pos += 4
        questions.append((name, qtype, qclass))
    records = []
    for _ in range(an + ns + ar):
        name, pos = decode_name(data, pos)
        rtype, rclass, ttl, rdlen = struct.unpack_from(">HHIH", data, pos)
        pos += 10
        records.append((name, rtype, rclass, ttl, data[pos : pos + rdlen], pos))
        pos += rdlen
    return ident, flags, questions, records


# -- netwerk -------------------------------------------------------------------------------------


def interfaces() -> list[tuple[str, str]]:
    """(naam, IPv4) van de netwerkkaarten waarop we aankondigen (niet lo, Docker, VPN)."""
    out = []
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for _, name in socket.if_nameindex():
            if name.startswith(SKIP_IFACES):
                continue
            try:
                req = struct.pack("256s", name.encode()[:15])
                res = fcntl.ioctl(probe.fileno(), 0x8915, req)  # SIOCGIFADDR
            except OSError:
                continue
            out.append((name, socket.inet_ntoa(res[20:24])))
    finally:
        probe.close()
    return out


def open_socket(addresses: list[str]) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    with contextlib.suppress(AttributeError, OSError):
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("", PORT))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
    for ip in addresses or ["0.0.0.0"]:
        mreq = socket.inet_aton(GROUP) + socket.inet_aton(ip)
        try:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        except OSError as e:
            log(f"multicast op {ip} lukt niet: {e}")
    return s


def send_all(s: socket.socket, data: bytes, addresses: list[str]) -> None:
    """Multicast op elke netwerkkaart."""
    for ip in addresses or ["0.0.0.0"]:
        with contextlib.suppress(OSError):
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            s.sendto(data, (GROUP, PORT))


# -- de printers ---------------------------------------------------------------------------------


def label(text: str, used: set[str]) -> str:
    """Een instantienaam (hoogstens 63 bytes, uniek)."""
    base = text.replace(".", " ").strip() or "Printer"
    while len(base.encode()) > 56:
        base = base[:-1]
    name, n = base, 2
    while name.lower() in used:
        name, n = f"{base} ({n})", n + 1
    used.add(name.lower())
    return name


def build(conf: dict, address: str) -> tuple[list[Record], str]:
    """Alle records voor deze stand; en de hostnaam (<naam>.local)."""
    host = f"{str(conf.get('host') or 'printserver').strip() or 'printserver'}.local"
    port = int(conf.get("port") or 0)
    records: list[Record] = []
    if not port:
        return records, host
    records.append(a(host, address))
    used: set[str] = set()
    kinds = ["_ipp._tcp"] + (["_ipps._tcp"] if conf.get("tls") else [])
    for kind in kinds:
        records.append(ptr("_services._dns-sd._udp.local", f"{kind}.local"))
    for p in conf.get("printers") or []:
        inst = label(str(p.get("info") or p.get("name") or "Printer"), used)
        pdl = [str(f) for f in p.get("pdl") or []]
        urf = [str(f) for f in p.get("urf") or []]
        if urf and "image/urf" not in pdl:
            pdl.append("image/urf")
        pdl_text = ",".join(pdl)
        while len(pdl_text) > 250:
            pdl_text = pdl_text.rsplit(",", 1)[0]
        items = [
            ("txtvers", "1"), ("qtotal", "1"), ("rp", str(p.get("rp") or "")),
            ("ty", str(p.get("make") or p.get("info") or "Printer")[:120]),
            ("product", f"({str(p.get('make') or 'Printer')[:100]})"),
            ("note", str(p.get("location") or "")[:120]), ("pdl", pdl_text),
            ("Color", "T" if p.get("color") else "F"), ("Duplex", "T" if p.get("duplex") else "F"),
            ("Copies", "T"), ("Collate", "T"), ("printer-state", "3"), ("kind", "document"),
            ("priority", "50"), ("adminurl", f"http://{address}:{port}/"),
            ("air", "username,password" if p.get("auth") else "none"),
        ]  # fmt: skip
        if urf:
            items.append(("URF", ",".join(urf)[:250]))
        if p.get("uuid"):
            items.append(("UUID", str(p["uuid"]).removeprefix("urn:uuid:")))
        for kind in kinds:
            full = f"{inst}.{kind}.local"
            records.append(ptr(f"{kind}.local", full))
            records.append(ptr(f"_universal._sub.{kind}.local", full))
            records.append(ptr(f"_print._sub.{kind}.local", full))
            records.append(srv(full, port, host))
            extra = [("TLS", "1.2")] if kind == "_ipps._tcp" else []
            records.append(txt(full, items + extra))
    return records, host


class Responder:
    def __init__(self) -> None:
        self.ifaces = interfaces()
        self.addresses = [ip for _, ip in self.ifaces]
        self.sock = open_socket(self.addresses)
        self.records: list[Record] = []
        self.conf_mtime = 0.0
        self.browse_mtime = 0.0
        self.found: dict[str, dict] = {}
        self.browsing_until = 0.0
        self.last_query = b""
        log("luistert op", ", ".join(f"{n} {ip}" for n, ip in self.ifaces) or "geen netwerkkaart")

    def address(self, conf: dict) -> str:
        wanted = str(conf.get("address") or "").strip()
        try:
            socket.inet_aton(wanted)
            return wanted
        except OSError:
            return self.addresses[0] if self.addresses else "127.0.0.1"

    def reload(self) -> None:
        path = DIR / "announce.json"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime == self.conf_mtime:
            return
        self.conf_mtime = mtime
        try:
            conf = json.loads(path.read_text()) if mtime else {}
        except (OSError, ValueError):
            conf = {}
        old = self.records
        self.records, host = build(conf, self.address(conf))
        gone = [r for r in old if all(r.name != n.name or r.rdata != n.rdata for n in self.records)]
        if gone:  # afscheid: TTL 0
            self.send([r.encode(0) for r in gone])
        if self.records:
            self.announce()
        printers = sum(1 for r in self.records if r.rtype == SRV)
        log(f"{printers} aankondiging(en) als {host}")

    def send(self, answers: list[bytes]) -> None:
        # In stukken: een bericht blijft onder 1400 bytes (geen fragmentatie)
        chunk: list[bytes] = []
        size = 12
        for rec in answers:
            if chunk and size + len(rec) > 1400:
                send_all(self.sock, message(chunk, []), self.addresses)
                chunk, size = [], 12
            chunk.append(rec)
            size += len(rec)
        if chunk:
            send_all(self.sock, message(chunk, []), self.addresses)

    def announce(self) -> None:
        for i in range(2):
            if i:
                time.sleep(1)
            self.send([r.encode() for r in self.records])

    def answer(self, data: bytes, src: tuple[str, int]) -> None:
        try:
            ident, flags, questions, records = parse(data)
        except (ValueError, struct.error, IndexError):
            return
        if flags & 0x8000:  # een antwoord: alleen interessant tijdens het zoeken
            if time.monotonic() < self.browsing_until:
                self.collect(data, records, src[0])
            return
        answers: list[Record] = []
        for qname, qtype, _ in questions:
            for r in self.records:
                if r.name.lower() == qname.lower() and qtype in (r.rtype, ANY) and r not in answers:
                    answers.append(r)
        if not answers:
            return
        extra: list[Record] = []
        for r in answers:
            if r.rtype == PTR:
                target, _ = decode_name(r.rdata, 0)
                extra += [x for x in self.records if x.name.lower() == target.lower()]
            if r.rtype in (PTR, SRV):
                extra += [x for x in self.records if x.rtype == A]
        extra = [x for i, x in enumerate(extra) if x not in answers and x not in extra[:i]]
        legacy = src[1] != PORT
        unicast = legacy or any(qclass & QU for _, _, qclass in questions)
        if legacy:  # gewone DNS-client: antwoord met de vraag erbij en hetzelfde id
            qbytes = b"".join(encode_name(q) + struct.pack(">HH", t, IN) for q, t, _ in questions)
            payload = message([r.encode(min(r.ttl, 10)) for r in answers],
                              [r.encode(min(r.ttl, 10)) for r in extra], ident, qbytes,
                              len(questions))  # fmt: skip
        else:
            payload = message([r.encode() for r in answers], [r.encode() for r in extra])
        with contextlib.suppress(OSError):
            if unicast:
                self.sock.sendto(payload, src)
            else:
                send_all(self.sock, payload, self.addresses)

    # -- zoeken -----------------------------------------------------------------------------

    def browse(self) -> None:
        path = DIR / "browse.request"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return
        if mtime == self.browse_mtime:
            return
        self.browse_mtime = mtime
        self.found = {}
        self.browsing_until = time.monotonic() + 3.0
        q = b"".join(encode_name(f"{k}.local") + struct.pack(">HH", PTR, IN) for k in
                     ("_ipp._tcp", "_ipps._tcp", "_pdl-datastream._tcp", "_printer._tcp"))  # fmt: skip
        query = struct.pack(">HHHHHH", 0, 0, 4, 0, 0, 0) + q
        self.last_query = query
        send_all(self.sock, query, self.addresses)
        log("zoeken in het netwerk")

    def collect(self, data: bytes, records: list, src: str) -> None:
        for name, rtype, _, ttl, rdata, pos in records:
            if ttl == 0:
                continue
            low = name.lower()
            if rtype == PTR:
                target, _ = decode_name(data, pos)
                kind = low.split("._sub.")[-1]
                if kind.startswith(("_ipp.", "_ipps.", "_pdl-datastream.", "_printer.")):
                    self.found.setdefault(target.lower(), {"instance": target, "kind": kind})
            elif rtype == SRV:
                _, _, port = struct.unpack_from(">HHH", rdata, 0)
                host, _ = decode_name(data, pos + 6)
                item = self.found.setdefault(low, {"instance": name, "kind": low.split(".", 1)[1]})
                item.update(port=port, host=host.lower(), ip=item.get("ip") or src)
            elif rtype == TXT:
                item = self.found.setdefault(low, {"instance": name, "kind": low.split(".", 1)[1]})
                keys, i = {}, 0
                while i < len(rdata):
                    n = rdata[i]
                    k, _, v = rdata[i + 1 : i + 1 + n].decode("utf-8", "replace").partition("=")
                    keys[k.lower()] = v
                    i += 1 + n
                item["txt"] = keys
            elif rtype == A:
                ip = socket.inet_ntoa(rdata[:4])
                for item in self.found.values():
                    if item.get("host") == low:
                        item["ip"] = ip
                self.found.setdefault("#hosts", {})[low] = ip

    def write_found(self) -> None:
        hosts = self.found.pop("#hosts", {})
        ours = {r.name.lower() for r in self.records if r.rtype == SRV}
        out = []
        for key, item in self.found.items():
            if key in ours or "port" not in item:
                continue
            ip = hosts.get(item.get("host", ""), item.get("ip", ""))
            txt_keys = item.get("txt") or {}
            rp = txt_keys.get("rp", "")
            kind = item["kind"]
            if kind.startswith("_ipps."):
                uri = f"ipps://{ip}:{item['port']}/{rp or 'ipp/print'}"
            elif kind.startswith("_ipp."):
                uri = f"ipp://{ip}:{item['port']}/{rp or 'ipp/print'}"
            elif kind.startswith("_pdl-datastream."):
                uri = f"socket://{ip}:{item['port']}"
            else:
                uri = f"lpd://{ip}/{rp or 'queue'}"
            pdl = txt_keys.get("pdl", "")
            out.append({
                "name": item["instance"].split("._", 1)[0],
                "uri": uri,
                "make": txt_keys.get("ty", "") or txt_keys.get("product", "").strip("()"),
                "driverless": kind.startswith(("_ipp.", "_ipps.")) and (
                    "urf" in txt_keys or any(f in pdl for f in (
                        "image/pwg-raster", "image/urf", "application/pdf"))),
                "kind": kind.split(".", 1)[0].lstrip("_"),
            })  # fmt: skip
        out.sort(key=lambda x: (x["name"].lower(), x["kind"]))
        tmp = DIR / "discovered.tmp"
        tmp.write_text(json.dumps(out, indent=1))
        os.replace(tmp, DIR / "discovered.json")
        log(f"{len(out)} printer(s) gevonden")
        self.found = {}

    def run(self) -> None:
        last_check = 0.0
        while True:
            now = time.monotonic()
            if now - last_check >= 2.0:
                last_check = now
                self.reload()
                self.browse()
                if self.browsing_until and now >= self.browsing_until:
                    self.browsing_until = 0.0
                    self.write_found()
            ready, _, _ = select.select([self.sock], [], [], 0.5)
            if ready:
                try:
                    data, src = self.sock.recvfrom(9000)
                except OSError:
                    continue
                if data == self.last_query:
                    continue  # onze eigen zoekvraag, terug via multicast
                self.answer(data, src)

    def goodbye(self) -> None:
        if self.records:
            self.send([r.encode(0) for r in self.records])


def main() -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    responder = Responder()
    try:
        responder.run()
    except KeyboardInterrupt:
        pass
    finally:
        responder.goodbye()


if __name__ == "__main__":
    import signal

    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    main()
