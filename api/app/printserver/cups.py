"""Praten met CUPS in de container printserver, via zijn Unix-socket in de gedeelde map.

CUPS luistert nergens op het netwerk (infra/printserver/cupsd.conf): wie bij de socket kan, is het
platform. Zijn regels laten daarom alles toe; wie wat mag, beslist de plugin (`config`, `front`).
"""

from __future__ import annotations

import asyncio
import contextlib
import struct
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx

from app.printserver import ipp

SOCKET = "cups.sock"
TIMEOUT = httpx.Timeout(30.0, connect=5.0)
# Een driverlijst is groot (duizenden PPD's) en verandert alleen met een nieuwe container
PPD_CACHE_S = 600.0
# Alle drivers (CUPS-Get-PPDs) zijn met de pakketten van de container ±60.000 attributen
CUPS_MAX_ATTRS = 1_000_000

PRINTER_ATTRS = (
    "printer-name",
    "printer-info",
    "printer-location",
    "printer-make-and-model",
    "device-uri",
    "printer-state",
    "printer-state-message",
    "printer-state-reasons",
    "printer-is-accepting-jobs",
    "printer-is-shared",
    "queued-job-count",
    "color-supported",
    "sides-supported",
    "document-format-supported",
    "urf-supported",
    "media-default",
    "printer-uuid",
    "printer-more-info",
    "printer-type",
)
JOB_ATTRS = (
    "job-id",
    "job-name",
    "job-state",
    "job-state-reasons",
    "job-originating-user-name",
    "job-printer-uri",
    "time-at-creation",
    "time-at-completed",
    "job-k-octets",
    "job-impressions-completed",
    "job-printer-state-message",
)
STATES = {3: "idle", 4: "processing", 5: "stopped"}
JOB_STATES = {
    3: "pending",
    4: "held",
    5: "processing",
    6: "stopped",
    7: "canceled",
    8: "aborted",
    9: "completed",
}


class CupsError(Exception):
    def __init__(self, message: str, status: int = ipp.INTERNAL_ERROR) -> None:
        super().__init__(message)
        self.status = status


class Unreachable(CupsError):
    """Geen CUPS: de container draait niet, of de map met de socket is niet gedeeld."""


def printer_uri(name: str) -> str:
    return f"ipp://localhost/printers/{name}"


def _values(attr: ipp.Attr | None) -> list[Any]:
    if attr is None:
        return []
    if attr.tag in (ipp.INTEGER, ipp.ENUM):
        return attr.ints()
    if attr.tag == ipp.BOOLEAN:
        return [raw != b"\0" for _, raw in attr.values]
    return attr.texts()


def as_dict(group: ipp.Group) -> dict[str, Any]:
    """Een groep als {naam: waarde of lijst}; enkelvoudige waarden zonder lijst."""
    out: dict[str, Any] = {}
    for a in group.attrs:
        vals = _values(a)
        out[a.name] = vals[0] if len(vals) == 1 else vals
    return out


class Cups:
    def __init__(self, folder: str | Path) -> None:
        self.folder = Path(folder)
        self._client: httpx.AsyncClient | None = None
        self._ids = 0
        self._ppds: tuple[float, list[dict[str, str]]] | None = None

    @property
    def socket(self) -> Path:
        return self.folder / SOCKET

    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            transport = httpx.AsyncHTTPTransport(uds=str(self.socket))
            self._client = httpx.AsyncClient(
                transport=transport, base_url="http://localhost", timeout=TIMEOUT
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            with contextlib.suppress(Exception):
                await self._client.aclose()
            self._client = None

    def next_id(self) -> int:
        self._ids = (self._ids + 1) % 0x7FFFFFFF or 1
        return self._ids

    async def forward(
        self, path: str, head: bytes, rest: AsyncIterator[bytes] | None, host: str
    ) -> bytes:
        """Een IPP-verzoek zoals het binnenkwam (met de eventueel gewijzigde attributen `head` en
        de rest van het document) naar CUPS; het antwoord als bytes."""

        async def body() -> AsyncIterator[bytes]:
            yield head
            if rest is not None:
                async for chunk in rest:
                    yield chunk

        try:
            res = await self.client().post(
                path,
                content=body(),
                headers={"Content-Type": "application/ipp", "Host": host or "localhost"},
                timeout=httpx.Timeout(None, connect=5.0),
            )
        except (httpx.TransportError, OSError) as e:
            await self.close()
            raise Unreachable(f"CUPS is niet bereikbaar ({e.__class__.__name__})") from e
        if res.status_code != 200:
            raise CupsError(f"CUPS antwoordt HTTP {res.status_code}")
        return res.content

    async def get(self, path: str) -> httpx.Response:
        """Een GET (pictogrammen van printers)."""
        try:
            return await self.client().get(path)
        except (httpx.TransportError, OSError) as e:
            await self.close()
            raise Unreachable("CUPS is niet bereikbaar") from e

    async def call(
        self, msg: ipp.Message, path: str = "/", data: bytes | AsyncIterator[bytes] | None = None
    ) -> ipp.Message:
        msg.request_id = self.next_id()
        head = msg.encode()

        async def once() -> AsyncIterator[bytes]:
            if isinstance(data, bytes):
                yield data
            elif data is not None:
                async for chunk in data:
                    yield chunk

        raw = await self.forward(path, head, once() if data is not None else None, "localhost")
        try:
            answer, _ = ipp.parse(raw, max_attrs=CUPS_MAX_ATTRS)
        except (ipp.Incomplete, ipp.Malformed) as e:
            raise CupsError("CUPS gaf een onleesbaar antwoord") from e
        if answer.code >= 0x0100:  # 0x0000-0x00FF: gelukt (eventueel met een kanttekening)
            message = answer.get("status-message")
            raise CupsError(
                message.text() if message else f"IPP-status {answer.code:#06x}", answer.code
            )
        return answer

    # -- lezen ----------------------------------------------------------------------------------

    async def alive(self) -> bool:
        if not self.socket.exists():
            return False
        try:
            await self.call(ipp.request(ipp.CUPS_GET_DEFAULT))
        except CupsError as e:
            return e.status == ipp.NOT_FOUND  # geen standaardprinter: CUPS leeft wel
        return True

    async def printers(self) -> list[dict[str, Any]]:
        try:
            answer = await self.call(
                ipp.request(
                    ipp.CUPS_GET_PRINTERS,
                    attrs=[
                        ("requested-attributes", [ipp.keyword(a) for a in PRINTER_ATTRS]),
                    ],
                )
            )
        except CupsError as e:
            if e.status == ipp.NOT_FOUND:  # nog geen enkele printer
                return []
            raise
        out = []
        for g in ipp.objects(answer, ipp.PRINTER):
            d = as_dict(g)
            d["state"] = STATES.get(d.get("printer-state", 0), "unknown")
            out.append(d)
        return out

    async def attributes(self, name: str) -> dict[str, Any]:
        answer = await self.call(
            ipp.request(
                ipp.GET_PRINTER_ATTRIBUTES,
                attrs=[
                    ("printer-uri", [ipp.uri(printer_uri(name))]),
                ],
            ),
            f"/printers/{name}",
        )
        groups = ipp.objects(answer, ipp.PRINTER)
        return as_dict(groups[0]) if groups else {}

    async def jobs(
        self,
        which: str = "not-completed",
        name: str | None = None,
        user: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        attrs: list[tuple[str, list]] = [
            ("printer-uri", [ipp.uri(printer_uri(name) if name else "ipp://localhost/")]),
            ("which-jobs", [ipp.keyword(which)]),
            ("limit", [ipp.integer(limit)]),
            ("requested-attributes", [ipp.keyword(a) for a in JOB_ATTRS]),
        ]
        if user:
            attrs += [("requesting-user-name", [ipp.name(user)]), ("my-jobs", [ipp.boolean(True)])]
        try:
            answer = await self.call(ipp.request(ipp.GET_JOBS, attrs=attrs))
        except CupsError as e:
            if e.status == ipp.NOT_FOUND:
                return []
            raise
        out = []
        for g in ipp.objects(answer, ipp.JOB):
            d = as_dict(g)
            d["state"] = JOB_STATES.get(d.get("job-state", 0), "unknown")
            uri = str(d.get("job-printer-uri") or "")
            d["printer"] = uri.rsplit("/", 1)[-1] if uri else ""
            out.append(d)
        return out

    async def job_owner(self, job_id: int) -> tuple[str, str] | None:
        """(eigenaar, printer) van een opdracht, of None als ze niet bestaat."""
        try:
            answer = await self.call(
                ipp.request(
                    ipp.GET_JOB_ATTRIBUTES,
                    attrs=[
                        ("printer-uri", [ipp.uri("ipp://localhost/")]),
                        ("job-id", [ipp.integer(job_id)]),
                        (
                            "requested-attributes",
                            [
                                ipp.keyword("job-originating-user-name"),
                                ipp.keyword("job-printer-uri"),
                            ],
                        ),
                    ],
                )
            )
        except CupsError:
            return None
        g = answer.group(ipp.JOB)
        if g is None:
            return None
        owner = g.get("job-originating-user-name")
        uri = g.get("job-printer-uri")
        return (owner.text() if owner else "", (uri.text() if uri else "").rsplit("/", 1)[-1])

    async def ppds(self) -> list[dict[str, str]]:
        """Alle drivers die CUPS kent (CUPS-Get-PPDs), tien minuten onthouden."""
        if self._ppds is not None and time.monotonic() - self._ppds[0] < PPD_CACHE_S:
            return self._ppds[1]
        answer = await self.call(
            ipp.request(
                ipp.CUPS_GET_PPDS,
                attrs=[
                    (
                        "requested-attributes",
                        [
                            ipp.keyword(a)
                            for a in (
                                "ppd-name",
                                "ppd-make",
                                "ppd-make-and-model",
                                "ppd-natural-language",
                            )
                        ],
                    ),
                ],
            )
        )
        out = []
        for g in ipp.objects(answer, ipp.PRINTER):
            d = as_dict(g)
            name = str(d.get("ppd-name") or "")
            if not name:
                continue
            lang = d.get("ppd-natural-language")
            out.append(
                {
                    "name": name,
                    "make": str(d.get("ppd-make") or ""),
                    "model": str(d.get("ppd-make-and-model") or name),
                    "lang": lang[0] if isinstance(lang, list) and lang else str(lang or ""),
                }
            )
        out.sort(key=lambda p: (p["make"].lower(), p["model"].lower()))
        self._ppds = (time.monotonic(), out)
        return out

    # -- wijzigen -------------------------------------------------------------------------------

    async def add_modify(
        self,
        name: str,
        *,
        uri: str,
        info: str,
        location: str,
        ppd_name: str | None,
        ppd_file: bytes | None,
        defaults: dict[str, str],
    ) -> None:
        printer_attrs = [
            ipp.Attr("device-uri", [ipp.uri(uri)]),
            ipp.Attr("printer-info", [ipp.text(info or name)]),
            ipp.Attr("printer-location", [ipp.text(location)]),
            # Gedeeld voor CUPS: zo antwoordt hij op elke naam waarmee wij hem aanspreken
            ipp.Attr("printer-is-shared", [ipp.boolean(True)]),
            ipp.Attr("printer-is-accepting-jobs", [ipp.boolean(True)]),
            ipp.Attr("printer-state", [ipp.enum(3)]),
        ]
        for key, value in defaults.items():
            printer_attrs.append(ipp.Attr(f"{key}-default", [ipp.keyword(value)]))
        msg = ipp.request(
            ipp.CUPS_ADD_MODIFY_PRINTER,
            attrs=[
                ("printer-uri", [ipp.uri(printer_uri(name))]),
            ],
        )
        if ppd_name is not None:
            msg.set("ppd-name", [ipp.name(ppd_name)])
        msg.groups.append(ipp.Group(ipp.PRINTER, printer_attrs))
        await self.call(msg, "/admin/", ppd_file)
        await self.call(
            ipp.request(
                ipp.CUPS_ACCEPT_JOBS,
                attrs=[
                    ("printer-uri", [ipp.uri(printer_uri(name))]),
                ],
            ),
            "/admin/",
        )
        await self.call(
            ipp.request(
                ipp.RESUME_PRINTER,
                attrs=[
                    ("printer-uri", [ipp.uri(printer_uri(name))]),
                ],
            ),
            "/admin/",
        )

    async def delete(self, name: str) -> None:
        with contextlib.suppress(CupsError):
            await self.call(
                ipp.request(
                    ipp.CUPS_DELETE_PRINTER,
                    attrs=[
                        ("printer-uri", [ipp.uri(printer_uri(name))]),
                    ],
                ),
                "/admin/",
            )

    async def set_default(self, name: str) -> None:
        await self.call(
            ipp.request(
                ipp.CUPS_SET_DEFAULT,
                attrs=[
                    ("printer-uri", [ipp.uri(printer_uri(name))]),
                ],
            ),
            "/admin/",
        )

    async def cancel(self, job_id: int) -> None:
        await self.call(
            ipp.request(
                ipp.CANCEL_JOB,
                attrs=[
                    ("printer-uri", [ipp.uri("ipp://localhost/")]),
                    ("job-id", [ipp.integer(job_id)]),
                    ("requesting-user-name", [ipp.name("platform")]),
                ],
            )
        )

    async def print_job(
        self,
        name: str,
        data: bytes | AsyncIterator[bytes],
        *,
        user: str,
        title: str,
        fmt: str = "application/octet-stream",
        options: dict[str, Any] | None = None,
    ) -> int:
        """Eén opdracht naar een wachtrij; geeft het job-id. `options`: copies (int), sides,
        media, print-color-mode, page-ranges ("1-3")."""
        msg = ipp.request(
            ipp.PRINT_JOB,
            attrs=[
                ("printer-uri", [ipp.uri(printer_uri(name))]),
                ("requesting-user-name", [ipp.name(user[:255])]),
                ("job-name", [ipp.name(title[:255] or "Opdracht")]),
                ("document-format", [ipp.text(fmt, ipp.MIME)]),
            ],
        )
        job = []
        for key, value in (options or {}).items():
            if value in (None, ""):
                continue
            if key == "copies":
                job.append(ipp.Attr("copies", [ipp.integer(max(1, min(int(value), 99)))]))
            elif key == "page-ranges":
                ranges = _page_ranges(str(value))
                if ranges:
                    job.append(ipp.Attr("page-ranges", ranges))
            else:
                job.append(ipp.Attr(key, [ipp.keyword(str(value))]))
        if job:
            msg.groups.append(ipp.Group(ipp.JOB, job))
        answer = await self.call(msg, f"/printers/{name}", data)
        g = answer.group(ipp.JOB)
        found = g.get("job-id") if g else None
        return found.int() if found else 0


def _page_ranges(text: str) -> list[tuple[int, bytes]]:
    """ "1-3,5" → rangeOfInteger-waarden; foute stukken vallen weg."""
    out = []
    for part in text.replace(" ", "").split(","):
        lo, _, hi = part.partition("-")
        try:
            a = int(lo)
            b = int(hi) if hi else a
        except ValueError:
            continue
        if 1 <= a <= b <= 100000:
            out.append((ipp.RANGE, struct.pack(">ii", a, b)))
    return out[:20]


async def wait_socket(cups: Cups, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if await cups.alive():
            return True
        await asyncio.sleep(0.5)
    return False
