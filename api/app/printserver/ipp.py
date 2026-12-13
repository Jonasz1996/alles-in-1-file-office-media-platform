"""Het berichtformaat van IPP (RFC 8010), zonder verlies: lezen, een paar attributen wijzigen en
weer schrijven geeft hetzelfde bericht terug, ook met collecties en onbekende waarden.

Een attribuut is een naam met een lijst (tag, ruwe bytes). Waarden zonder naam horen bij het
vorige attribuut (1setOf, en ook de binnenkant van een collectie): zo blijft alles in dezelfde
volgorde staan zonder dat we collecties hoeven te begrijpen.
"""

from __future__ import annotations

import struct
from collections.abc import Iterable
from dataclasses import dataclass, field

# Groepen
OPERATION, JOB, END, PRINTER, UNSUPPORTED_GROUP = 0x01, 0x02, 0x03, 0x04, 0x05

# Waarden
UNSUPPORTED_VALUE, UNKNOWN, NO_VALUE = 0x10, 0x12, 0x13
INTEGER, BOOLEAN, ENUM = 0x21, 0x22, 0x23
OCTETS, DATETIME, RESOLUTION, RANGE = 0x30, 0x31, 0x32, 0x33
BEGIN_COLLECTION, TEXT_LANG, NAME_LANG, END_COLLECTION = 0x34, 0x35, 0x36, 0x37
TEXT, NAME, KEYWORD, URI, URI_SCHEME, CHARSET, LANGUAGE, MIME = (
    0x41,
    0x42,
    0x44,
    0x45,
    0x46,
    0x47,
    0x48,
    0x49,
)
MEMBER_NAME = 0x4A

# Operaties
PRINT_JOB, PRINT_URI, VALIDATE_JOB, CREATE_JOB, SEND_DOCUMENT, SEND_URI = (
    0x02,
    0x03,
    0x04,
    0x05,
    0x06,
    0x07,
)
CANCEL_JOB, GET_JOB_ATTRIBUTES, GET_JOBS, GET_PRINTER_ATTRIBUTES = 0x08, 0x09, 0x0A, 0x0B
HOLD_JOB, RELEASE_JOB, RESTART_JOB = 0x0C, 0x0D, 0x0E
PAUSE_PRINTER, RESUME_PRINTER, PURGE_JOBS = 0x10, 0x11, 0x12
SET_PRINTER_ATTRIBUTES, SET_JOB_ATTRIBUTES, GET_PRINTER_SUPPORTED_VALUES = 0x13, 0x14, 0x15
CANCEL_JOBS, CANCEL_MY_JOBS, RESUBMIT_JOB, CLOSE_JOB = 0x38, 0x39, 0x3A, 0x3B
IDENTIFY_PRINTER, VALIDATE_DOCUMENT = 0x3C, 0x3D
CUPS_GET_DEFAULT, CUPS_GET_PRINTERS, CUPS_ADD_MODIFY_PRINTER = 0x4001, 0x4002, 0x4003
CUPS_DELETE_PRINTER, CUPS_GET_CLASSES = 0x4004, 0x4005
CUPS_ACCEPT_JOBS, CUPS_REJECT_JOBS, CUPS_SET_DEFAULT = 0x4008, 0x4009, 0x400A
CUPS_GET_DEVICES, CUPS_GET_PPDS, CUPS_MOVE_JOB = 0x400B, 0x400C, 0x400D
CUPS_GET_PPD = 0x400F

# Statuscodes
OK, OK_IGNORED = 0x0000, 0x0001
BAD_REQUEST, FORBIDDEN, NOT_AUTHENTICATED, NOT_AUTHORIZED = 0x0400, 0x0401, 0x0402, 0x0403
NOT_POSSIBLE, NOT_FOUND, DOCUMENT_FORMAT = 0x0404, 0x0406, 0x040A
INTERNAL_ERROR, OPERATION_NOT_SUPPORTED, SERVICE_UNAVAILABLE = 0x0500, 0x0501, 0x0502
VERSION_NOT_SUPPORTED = 0x0503

# De operaties die een opdracht aanmaken of er iets aan doen
SUBMIT = frozenset({PRINT_JOB, PRINT_URI, CREATE_JOB})
JOB_OPS = frozenset(
    {
        SEND_DOCUMENT,
        SEND_URI,
        CANCEL_JOB,
        GET_JOB_ATTRIBUTES,
        HOLD_JOB,
        RELEASE_JOB,
        RESTART_JOB,
        SET_JOB_ATTRIBUTES,
        CLOSE_JOB,
        RESUBMIT_JOB,
    }
)
# Alleen lezen over de printer, zonder iets van iemand
READ_OPS = frozenset(
    {
        GET_PRINTER_ATTRIBUTES,
        VALIDATE_JOB,
        VALIDATE_DOCUMENT,
        GET_PRINTER_SUPPORTED_VALUES,
        CUPS_GET_DEFAULT,
        CUPS_GET_PRINTERS,
        CUPS_GET_CLASSES,
        CUPS_GET_PPD,
    }
)

_TEXTUAL = frozenset({TEXT, NAME, KEYWORD, URI, URI_SCHEME, CHARSET, LANGUAGE, MIME, MEMBER_NAME})
_MAX_ATTRS = 4096


class Incomplete(Exception):
    """Er is nog niet genoeg binnen om de attributen helemaal te lezen."""


class Malformed(Exception):
    """Geen geldig IPP-bericht."""


class BadVersion(Malformed):
    """Een IPP-versie die we niet spreken (alleen 1.x en 2.x); het antwoord is een IPP-status."""

    def __init__(self, request_id: int) -> None:
        super().__init__("versie")
        self.request_id = request_id


@dataclass
class Attr:
    name: str
    values: list[tuple[int, bytes]]

    @property
    def tag(self) -> int:
        return self.values[0][0] if self.values else NO_VALUE

    def texts(self) -> list[str]:
        out = []
        for tag, raw in self.values:
            if tag in _TEXTUAL:
                out.append(raw.decode("utf-8", "replace"))
            elif tag in (TEXT_LANG, NAME_LANG) and len(raw) >= 4:
                n = struct.unpack_from(">H", raw, 0)[0]
                m = struct.unpack_from(">H", raw, 2 + n)[0]
                out.append(raw[4 + n : 4 + n + m].decode("utf-8", "replace"))
        return out

    def text(self, default: str = "") -> str:
        got = self.texts()
        return got[0] if got else default

    def ints(self) -> list[int]:
        return [
            struct.unpack(">i", raw)[0]
            for tag, raw in self.values
            if tag in (INTEGER, ENUM) and len(raw) == 4
        ]

    def int(self, default: int = 0) -> int:
        got = self.ints()
        return got[0] if got else default

    def bool(self, default: bool = False) -> bool:
        for tag, raw in self.values:
            if tag == BOOLEAN and len(raw) == 1:
                return raw != b"\0"
        return default


@dataclass
class Group:
    tag: int
    attrs: list[Attr] = field(default_factory=list)

    def get(self, name: str) -> Attr | None:
        for a in self.attrs:
            if a.name == name:
                return a
        return None

    def set(self, name: str, values: list[tuple[int, bytes]]) -> None:
        for a in self.attrs:
            if a.name == name:
                a.values = values
                return
        self.attrs.append(Attr(name, values))

    def drop(self, name: str) -> None:
        self.attrs = [a for a in self.attrs if a.name != name]


@dataclass
class Message:
    code: int  # de operatie (verzoek) of de status (antwoord)
    request_id: int
    groups: list[Group] = field(default_factory=list)
    version: tuple[int, int] = (2, 0)

    def group(self, tag: int, *, create: bool = False) -> Group | None:
        for g in self.groups:
            if g.tag == tag:
                return g
        if not create:
            return None
        g = Group(tag)
        # De operatiegroep staat altijd eerst
        if tag == OPERATION:
            self.groups.insert(0, g)
        else:
            self.groups.append(g)
        return g

    def get(self, name: str, tag: int | None = OPERATION) -> Attr | None:
        for g in self.groups:
            if tag is not None and g.tag != tag:
                continue
            found = g.get(name)
            if found is not None:
                return found
        return None

    def set(self, name: str, values: list[tuple[int, bytes]], tag: int = OPERATION) -> None:
        g = self.group(tag, create=True)
        assert g is not None
        g.set(name, values)

    def encode(self) -> bytes:
        out = bytearray(struct.pack(">BBHI", *self.version, self.code, self.request_id))
        for g in self.groups:
            out.append(g.tag)
            for a in g.attrs:
                name = a.name.encode()
                for i, (tag, raw) in enumerate(a.values or [(NO_VALUE, b"")]):
                    n = name if i == 0 else b""
                    out += struct.pack(">BH", tag, len(n)) + n + struct.pack(">H", len(raw)) + raw
        out.append(END)
        return bytes(out)


def parse(data: bytes, max_attrs: int = _MAX_ATTRS) -> tuple[Message, int]:
    """Leest de kop en alle attributen. Geeft het bericht en waar de gegevens beginnen (wat na
    end-of-attributes komt: het document). Incomplete als er nog bytes ontbreken. `max_attrs`
    beschermt de voordeur; een antwoord van CUPS (alle drivers) mag veel meer."""
    if len(data) < 9:
        raise Incomplete
    major, minor, code, request_id = struct.unpack_from(">BBHI", data, 0)
    if major not in (1, 2):
        raise BadVersion(request_id)
    msg = Message(code, request_id, [], (major, minor))
    pos = 8
    group: Group | None = None
    last: Attr | None = None
    count = 0
    while True:
        if pos >= len(data):
            raise Incomplete
        tag = data[pos]
        pos += 1
        if tag == END:
            return msg, pos
        if tag < 0x10:  # een nieuwe groep
            group = Group(tag)
            msg.groups.append(group)
            last = None
            continue
        if group is None:
            raise Malformed("waarde buiten een groep")
        if tag == 0x7F:  # uitgebreide tag: de echte tag staat in 4 bytes erachter
            raise Malformed("uitgebreide tag")
        if pos + 2 > len(data):
            raise Incomplete
        (nlen,) = struct.unpack_from(">H", data, pos)
        pos += 2
        if pos + nlen + 2 > len(data):
            raise Incomplete
        name = data[pos : pos + nlen].decode("utf-8", "replace")
        pos += nlen
        (vlen,) = struct.unpack_from(">H", data, pos)
        pos += 2
        if pos + vlen > len(data):
            raise Incomplete
        raw = bytes(data[pos : pos + vlen])
        pos += vlen
        if nlen:
            count += 1
            if count > max_attrs:
                raise Malformed("te veel attributen")
            last = Attr(name, [(tag, raw)])
            group.attrs.append(last)
        elif last is None:
            raise Malformed("extra waarde zonder attribuut")
        else:
            last.values.append((tag, raw))


# -- waarden maken -------------------------------------------------------------------------------


def text(value: str, tag: int = TEXT) -> tuple[int, bytes]:
    return tag, value.encode()[:1023]


def name(value: str) -> tuple[int, bytes]:
    return text(value, NAME)


def keyword(value: str) -> tuple[int, bytes]:
    return text(value, KEYWORD)


def uri(value: str) -> tuple[int, bytes]:
    return text(value, URI)


def integer(value: int, tag: int = INTEGER) -> tuple[int, bytes]:
    return tag, struct.pack(">i", value)


def enum(value: int) -> tuple[int, bytes]:
    return integer(value, ENUM)


def boolean(value: bool) -> tuple[int, bytes]:
    return BOOLEAN, b"\x01" if value else b"\x00"


def request(code: int, request_id: int = 1, attrs: Iterable[tuple[str, list]] = ()) -> Message:
    """Een verzoek met de verplichte operatie-attributen (charset en taal) en daarna `attrs`."""
    g = Group(
        OPERATION,
        [
            Attr("attributes-charset", [text("utf-8", CHARSET)]),
            Attr("attributes-natural-language", [text("nl", LANGUAGE)]),
        ],
    )
    for n, values in attrs:
        g.attrs.append(Attr(n, list(values)))
    return Message(code, request_id, [g])


def response(status: int, request_id: int, message: str = "") -> Message:
    """Een antwoord van ons zelf (een weigering), zoals een printer het geeft."""
    g = Group(
        OPERATION,
        [
            Attr("attributes-charset", [text("utf-8", CHARSET)]),
            Attr("attributes-natural-language", [text("nl", LANGUAGE)]),
        ],
    )
    if message:
        g.attrs.append(Attr("status-message", [text(message)]))
    return Message(status, request_id, [g], (2, 0))


def objects(msg: Message, tag: int) -> list[Group]:
    """Alle groepen van één soort (bv. één per printer of opdracht in een lijst)."""
    return [g for g in msg.groups if g.tag == tag]
