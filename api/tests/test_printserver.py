"""Plugin printserver (docs/printserver.md): de voordeur (IPP/ipps, LPD, raw, SMB) en Beheer, tegen
een nep-CUPS op een Unix-socket (zoals de container hem deelt). De echte CUPS 2.4 en de
aankondiger draaien in infra/printserver; die test Jonas op de cluster."""

from __future__ import annotations

import asyncio
import json
import shutil
import ssl
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import anyio.to_thread
import httpx
import pytest
import uvicorn

from app.plugins import catalog
from app.printserver import config, ipp, serve
from tests.conftest import ADMIN
from tests.test_nas_sftp import free_port, rt  # noqa: F401

pytestmark = pytest.mark.anyio

ADM = "/api/v1/admin/printserver"
USR = "/api/v1/printserver"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"


# -- nep-CUPS --------------------------------------------------------------------------------------


class FakeCups:
    """Genoeg van CUPS (IPP over HTTP op cups.sock) voor de plugin: wachtrijen, opdrachten,
    drivers. Onthoudt wat er binnenkwam."""

    def __init__(self) -> None:
        self.printers: dict[str, dict[str, Any]] = {}
        self.jobs: list[dict[str, Any]] = []
        self.default: str | None = None
        self.seen: list[ipp.Message] = []
        self.hosts: list[str] = []

    @staticmethod
    def _name(path: str, msg: ipp.Message) -> str | None:
        uri = msg.get("printer-uri")
        text = uri.text() if uri else path
        if "/printers/" in text:
            return text.rsplit("/printers/", 1)[1].strip("/")
        return None

    def _printer_group(self, name: str, want: ipp.Attr | None = None) -> ipp.Group:
        p = self.printers[name]
        model = {"everywhere": "HP LaserJet (driverloos)", "raw": "Local Raw Printer"}.get(
            p.get("ppd") or "", "Generic PostScript Printer"
        )
        attrs = [
            ipp.Attr("printer-name", [ipp.name(name)]),
            ipp.Attr("printer-uri-supported", [ipp.uri(f"ipp://localhost/printers/{name}")]),
            ipp.Attr("uri-authentication-supported", [ipp.keyword("requesting-user-name")]),
            ipp.Attr("uri-security-supported", [ipp.keyword("none")]),
            ipp.Attr("printer-info", [ipp.text(p.get("info", name))]),
            ipp.Attr("printer-location", [ipp.text(p.get("location", ""))]),
            ipp.Attr("printer-make-and-model", [ipp.text(model)]),
            ipp.Attr("device-uri", [ipp.uri(p.get("uri", ""))]),
            ipp.Attr("printer-state", [ipp.enum(3)]),
            ipp.Attr("printer-is-accepting-jobs", [ipp.boolean(True)]),
            ipp.Attr("queued-job-count", [ipp.integer(0)]),
            ipp.Attr("color-supported", [ipp.boolean(False)]),
            ipp.Attr(
                "sides-supported", [ipp.keyword("one-sided"), ipp.keyword("two-sided-long-edge")]
            ),
            ipp.Attr(
                "document-format-supported",
                [
                    ipp.text(f, ipp.MIME)
                    for f in ("application/octet-stream", "application/pdf", "image/urf")
                ],
            ),
            ipp.Attr(
                "urf-supported", [ipp.keyword("V1.4"), ipp.keyword("W8"), ipp.keyword("RS300")]
            ),
            # Zoals CUPS: een standaard uit de PPD en dezelfde uit printers.conf
            ipp.Attr("media-default", [ipp.keyword("na_letter_8.5x11in")]),
            ipp.Attr("media-default", [ipp.keyword(p.get("media", "iso_a4_210x297mm"))]),
            ipp.Attr("printer-uuid", [ipp.uri(f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, name)}")]),
        ]
        # Zoals cupsd: alleen wat gevraagd is
        asked = set(want.texts()) if want is not None else {"all"}
        if not asked & {"all", "printer-description"}:
            attrs = [a for a in attrs if a.name in asked]
        return ipp.Group(ipp.PRINTER, attrs)

    def _job_group(self, j: dict[str, Any]) -> ipp.Group:
        return ipp.Group(
            ipp.JOB,
            [
                ipp.Attr("job-id", [ipp.integer(j["id"])]),
                ipp.Attr("job-name", [ipp.name(j["name"])]),
                ipp.Attr("job-state", [ipp.enum(j["state"])]),
                ipp.Attr("job-originating-user-name", [ipp.name(j["user"])]),
                ipp.Attr("job-printer-uri", [ipp.uri(f"ipp://localhost/printers/{j['printer']}")]),
                ipp.Attr("time-at-creation", [ipp.integer(int(j["at"]))]),
                ipp.Attr("job-k-octets", [ipp.integer(len(j["data"]) // 1024)]),
            ],
        )

    def handle(self, path: str, msg: ipp.Message, data: bytes) -> ipp.Message:
        self.seen.append(msg)
        op = msg.code
        name = self._name(path, msg)
        answer = ipp.response(ipp.OK, msg.request_id)

        def missing() -> ipp.Message:
            return ipp.response(ipp.NOT_FOUND, msg.request_id, "The printer does not exist")

        want = msg.get("requested-attributes")
        if op == ipp.CUPS_GET_DEFAULT:
            if self.default not in self.printers:
                return ipp.response(ipp.NOT_FOUND, msg.request_id, "No default printer")
            answer.groups.append(self._printer_group(self.default, want))
        elif op == ipp.CUPS_GET_PRINTERS:
            if not self.printers:
                return ipp.response(ipp.NOT_FOUND, msg.request_id, "No printers")
            answer.groups += [self._printer_group(n, want) for n in self.printers]
        elif op in (ipp.GET_PRINTER_ATTRIBUTES, ipp.VALIDATE_JOB):
            if name is None or name not in self.printers:
                return missing()
            if op == ipp.GET_PRINTER_ATTRIBUTES:
                answer.groups.append(self._printer_group(name, want))
        elif op == ipp.CUPS_ADD_MODIFY_PRINTER:
            assert name is not None
            p = self.printers.setdefault(name, {})
            ppd = msg.get("ppd-name")
            p["ppd"] = ppd.text() if ppd else ("upload" if data else p.get("ppd", ""))
            if data:
                p["ppd_file"] = data
            group = msg.group(ipp.PRINTER)
            assert group is not None
            for a in group.attrs:
                if a.name == "device-uri":
                    p["uri"] = a.text()
                elif a.name == "printer-info":
                    p["info"] = a.text()
                elif a.name == "printer-location":
                    p["location"] = a.text()
                elif a.name == "media-default":
                    p["media"] = a.text()
                elif a.name == "sides-default":
                    p["sides"] = a.text()
        elif op == ipp.CUPS_DELETE_PRINTER:
            if name not in self.printers:
                return missing()
            self.printers.pop(name)
        elif op == ipp.CUPS_SET_DEFAULT:
            self.default = name
        elif op in (ipp.CUPS_ACCEPT_JOBS, ipp.RESUME_PRINTER):
            if name not in self.printers:
                return missing()
        elif op == ipp.PRINT_JOB:
            if name is None or name not in self.printers:
                return missing()
            # Zoals cupsd: van "localhost" (de socket) telt job-originating-user-name
            user = msg.get("job-originating-user-name", None) or msg.get("requesting-user-name")
            host = msg.get("job-originating-host-name", None)
            title = msg.get("job-name")
            fmt = msg.get("document-format")
            job_group = msg.group(ipp.JOB)
            job = {
                "id": len(self.jobs) + 1,
                "printer": name,
                "user": user.text() if user else "",
                "host": host.text() if host else "localhost",
                "name": title.text() if title else "",
                "format": fmt.text() if fmt else "",
                "data": data,
                "state": 3,
                "at": time.time(),
                "options": {a.name: a.values for a in (job_group.attrs if job_group else [])},
            }
            self.jobs.append(job)
            answer.groups.append(
                ipp.Group(
                    ipp.JOB,
                    [
                        ipp.Attr("job-id", [ipp.integer(job["id"])]),
                        ipp.Attr("job-state", [ipp.enum(3)]),
                    ],
                )
            )
        elif op == ipp.GET_JOBS:
            which = msg.get("which-jobs")
            done = (which.text() if which else "not-completed") == "completed"
            mine = msg.get("my-jobs")
            user = msg.get("requesting-user-name")
            for j in self.jobs:
                if (j["state"] >= 7) != done:
                    continue
                if mine and mine.bool() and user and j["user"] != user.text():
                    continue
                if name and j["printer"] != name:
                    continue
                answer.groups.append(self._job_group(j))
        elif op in (ipp.GET_JOB_ATTRIBUTES, ipp.CANCEL_JOB):
            job_id = msg.get("job-id")
            found = [j for j in self.jobs if job_id and j["id"] == job_id.int()]
            if not found:
                return ipp.response(ipp.NOT_FOUND, msg.request_id, "Job does not exist")
            if op == ipp.CANCEL_JOB:
                found[0]["state"] = 7
            else:
                answer.groups.append(self._job_group(found[0]))
        elif op == ipp.CUPS_GET_PPDS:
            for ppd_name, make, model in (
                ("drv:///sample.drv/generic.ppd", "Generic", "Generic PostScript Printer"),
                ("lsb/usr/brlaser/br2350.ppd", "Brother", "Brother HL-L2350DW series, brlaser"),
                ("hplip:0/ppd/hplip/HP/hp-laserjet_pro_m404.ppd", "HP", "HP LaserJet Pro M404"),
            ):
                answer.groups.append(
                    ipp.Group(
                        ipp.PRINTER,
                        [
                            ipp.Attr("ppd-name", [ipp.name(ppd_name)]),
                            ipp.Attr("ppd-make", [ipp.text(make)]),
                            ipp.Attr("ppd-make-and-model", [ipp.text(model)]),
                            ipp.Attr("ppd-natural-language", [ipp.text("en", ipp.LANGUAGE)]),
                        ],
                    )
                )
        else:
            return ipp.response(ipp.OPERATION_NOT_SUPPORTED, msg.request_id, "Not supported")
        return answer

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return
        body = bytearray()
        while True:
            m = await receive()
            body += m.get("body", b"")
            if not m.get("more_body"):
                break
        headers = dict(scope["headers"])
        self.hosts.append(headers.get(b"host", b"").decode())
        if scope["method"] == "GET":
            status, ctype, out = 404, b"text/plain", b"niet gevonden"
            if scope["path"].startswith("/icons/"):
                status, ctype, out = 200, b"image/png", b"\x89PNG\r\n\x1a\nnep"
        else:
            msg, used = ipp.parse(bytes(body), max_attrs=100_000)
            status, ctype = 200, b"application/ipp"
            out = self.handle(scope["path"], msg, bytes(body[used:])).encode()
        await send(
            {"type": "http.response.start", "status": status, "headers": [(b"content-type", ctype)]}
        )
        await send({"type": "http.response.body", "body": out})


@pytest.fixture
async def cups():
    """Nep-CUPS op <map>/cups.sock (een korte map: een Unix-socket mag hoogstens 107 tekens)."""
    folder = Path(tempfile.mkdtemp(prefix="ps-"))
    fake = FakeCups()
    server = uvicorn.Server(
        uvicorn.Config(fake, uds=str(folder / "cups.sock"), log_level="warning", lifespan="off")
    )
    task = asyncio.create_task(server.serve())
    for _ in range(200):
        if server.started:
            break
        await asyncio.sleep(0.02)
    assert server.started
    fake.folder = folder  # type: ignore[attr-defined]
    yield fake
    server.should_exit = True
    await task
    shutil.rmtree(folder, ignore_errors=True)  # noqa: ASYNC240


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(serve, "CHECK_S", 0.1)
    monkeypatch.setattr(serve, "RECONCILE_S", 0.3)
    monkeypatch.setattr(serve, "EVERYWHERE_S", 0.5)


async def until(check, seconds: float = 8.0):
    end = time.monotonic() + seconds
    while True:
        value = check()
        if value:
            return value
        if time.monotonic() > end:
            raise AssertionError("gebeurde niet op tijd")
        await asyncio.sleep(0.05)


async def printserver_on(client, headers, rt, folder: Path, **extra) -> dict[str, int]:  # noqa: F811
    ports = {"ipp_port": free_port(), "lpd_port": free_port()}
    values = {**ports, "socket_dir": str(folder), "address": "192.0.2.10", **extra}
    r = await client.put(
        f"/api/v1/admin/plugins/{serve.PLUGIN}/options", headers=headers, json={"values": values}
    )
    assert r.status_code == 200, r.text
    r = await client.post(f"/api/v1/admin/plugins/{serve.PLUGIN}/enable", headers=headers)
    assert r.status_code == 200, r.text
    await rt.refresh()
    await until(lambda: serve.RUNNING is not None and serve.STATUS.cups)
    await until(lambda: "ipp" in serve.STATUS.listening and "lpd" in serve.STATUS.listening)
    return ports


async def put_printer(client, headers, **fields) -> dict:
    body = {"uri": "socket://192.0.2.50:9100", "driver": "generic-ps", **fields}
    r = await client.put(f"{ADM}/printers/{body['name']}", headers=headers, json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def login_as(client, admin_headers, email: str, role: str = "user") -> tuple[dict, str]:
    new = {"email": email, "display_name": email.split("@")[0].title(), "password": "lang-genoeg-1"}
    if role != "user":
        new["role"] = role
    r = await client.post("/api/v1/users", json=new, headers=admin_headers)
    assert r.status_code in (200, 201), r.text
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": new["password"]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}, r.json().get("user", {}).get(
        "id", ""
    )


def ipp_request(op: int, uri: str, user: str = "iemand", **extra) -> bytes:
    attrs: list[tuple[str, list]] = [
        ("printer-uri", [ipp.uri(uri)]),
        ("requesting-user-name", [ipp.name(user)]),
    ]
    for key, value in extra.items():
        attrs.append((key.replace("_", "-"), value))
    return ipp.request(op, attrs=attrs).encode()


def ipp_answer(res: httpx.Response) -> ipp.Message:
    assert res.status_code == 200, (res.status_code, res.text[:200])
    return ipp.parse(res.content)[0]


# -- zonder netwerk --------------------------------------------------------------------------------


def test_ipp_heen_en_terug_zonder_verlies():
    msg = ipp.request(
        ipp.PRINT_JOB,
        attrs=[
            ("printer-uri", [ipp.uri("ipp://h/printers/A")]),
            ("job-name", [ipp.name("Brief é")]),
            ("copies", [ipp.integer(2)]),
        ],
    )
    msg.groups.append(
        ipp.Group(
            ipp.JOB,
            [
                ipp.Attr("sides", [ipp.keyword("two-sided-long-edge")]),
                # Een collectie (media-col): de binnenkant blijft precies staan
                ipp.Attr(
                    "media-col",
                    [
                        (ipp.BEGIN_COLLECTION, b""),
                        (ipp.MEMBER_NAME, b"media-size-name"),
                        (ipp.KEYWORD, b"iso_a4_210x297mm"),
                        (ipp.END_COLLECTION, b""),
                    ],
                ),
            ],
        )
    )
    raw = msg.encode() + b"%PDF-data"
    back, used = ipp.parse(raw)
    assert back.encode() == raw[:used] and raw[used:] == b"%PDF-data"
    assert back.get("job-name").text() == "Brief é" and back.get("copies").int() == 2
    with pytest.raises(ipp.Incomplete):
        ipp.parse(raw[: used - 3])
    with pytest.raises(ipp.Malformed):
        ipp.parse(b"\x09\x00" + raw[2:])
    many = ipp.request(ipp.GET_JOBS, attrs=[(f"a{i}", [ipp.integer(i)]) for i in range(50)])
    with pytest.raises(ipp.Malformed):
        ipp.parse(many.encode(), max_attrs=20)


def test_rechten_en_toestellen_zonder_login():
    group = uuid.uuid4()
    lan = config.Printer(name="Hal", uri="ipp://1.2.3.4/ipp/print", access="lan")
    users = config.Printer(name="Bureau", uri="socket://1.2.3.4", driver="generic-pcl")
    chosen = config.Printer(
        name="Foto", uri="lpd://1.2.3.4/q", driver="raw", access="chosen", groups=[group]
    )
    anon = config.Who(ip="192.0.2.7")
    user = config.Who(user_id=uuid.uuid4(), email="an@x.be")
    guest = config.Who(user_id=uuid.uuid4(), email="gast@x.be", guest=True)
    member = config.Who(user_id=uuid.uuid4(), email="lid@x.be", groups=frozenset({group}))
    boss = config.Who(user_id=uuid.uuid4(), email="baas@x.be", admin=True)
    assert config.may_print(lan, anon) and anon.ident == "anoniem@192.0.2.7"
    assert not config.may_print(users, anon) and config.may_print(users, user)
    assert not config.may_print(users, guest)
    assert config.may_print(chosen, member) and not config.may_print(chosen, user)
    assert config.may_print(chosen, boss)
    assert config.needs_login(users) and not config.needs_login(lan)

    clients = config.parse_clients(
        "192.0.2.0/24 Iedereen@x.be; 192.0.2.7 an@x.be\nfout regel, 10.0.0.1 geen-email"
    )
    assert [e for _, e in clients] == ["iedereen@x.be", "an@x.be"]
    assert config.client_email(clients, "192.0.2.7") == "an@x.be"  # de smalste regel
    assert config.client_email(clients, "::ffff:192.0.2.8") == "iedereen@x.be"
    assert config.client_email(clients, "10.0.0.1") is None

    def problem(*printers: config.Printer) -> str | None:
        return config.check(config.Config(printers=list(printers)))

    assert problem(users, lan, chosen) is None
    assert "staat er al" in problem(users, config.Printer(name="bureau", uri="lpd://h/q"))
    raw_a = config.Printer(name="A", uri="socket://h", driver="raw", raw_port=9100)
    raw_b = config.Printer(name="B", uri="socket://h", driver="raw", raw_port=9100)
    assert "9100" in problem(raw_a, raw_b)
    everywhere = config.Printer(name="E", uri="socket://h", driver="everywhere")
    assert "ipp://" in problem(everywhere)
    assert problem(everywhere.model_copy(update={"uri": "ipps://h/ipp/print"})) is None
    with pytest.raises(ValueError):
        config.Printer(name="slecht naam", uri="socket://h")
    with pytest.raises(ValueError):
        config.Printer(name="X", uri="dnssd://Printer._ipp._tcp.local/")
    with pytest.raises(ValueError):
        config.Printer(name="X", uri="socket://h", raw_port=8080)


def test_plugin_in_de_catalogus():
    plugin = catalog.by_id()[serve.PLUGIN]
    assert plugin.off_by_default
    assert ("smb_printer", "app.printserver.smbprint:HOOK") in plugin.hooks
    assert plugin.tasks == ("app.printserver.serve:serve",)


# -- met de plugin aan -----------------------------------------------------------------------------


async def test_uit_betekent_geen_routes(client, admin, rt):  # noqa: F811
    headers, _ = admin
    assert (await client.get(USR, headers=headers)).status_code == 404
    assert (await client.get(ADM, headers=headers)).status_code == 404
    assert serve.RUNNING is None


async def test_beheer_zet_de_wachtrijen_in_cups(client, admin, settings, rt, cups, fast):  # noqa: F811
    headers, _ = admin
    await printserver_on(client, headers, rt, cups.folder)
    await put_printer(
        client,
        headers,
        name="Bureau",
        info="Bureauprinter",
        location="Boven",
        defaults={"media": "iso_a4_210x297mm", "sides": "two-sided-long-edge"},
        default=True,
    )
    await put_printer(
        client,
        headers,
        name="Hal",
        driver="raw",
        access="lan",
        raw_port=9105,
        uri="lpd://192.0.2.51/queue",
    )
    await until(lambda: {"Bureau", "Hal"} <= set(cups.printers))
    bureau = cups.printers["Bureau"]
    assert bureau["uri"] == "socket://192.0.2.50:9100" and bureau["info"] == "Bureauprinter"
    assert (
        bureau["ppd"] == "drv:///sample.drv/generic.ppd"
        and bureau["sides"] == "two-sided-long-edge"
    )
    assert cups.printers["Hal"]["ppd"] == "raw"
    await until(lambda: cups.default == "Bureau")

    # Wat toegepast is, staat naast de socket; de aankondiging (mDNS) ook
    applied = json.loads((cups.folder / "platform" / "applied.json").read_text())
    assert set(applied) == {"Bureau", "Hal"}
    announce = await until(lambda: _json(cups.folder / "platform" / "announce.json"))
    assert announce["address"] == "192.0.2.10" and announce["host"] == "printserver"
    by_name = {p["name"]: p for p in announce["printers"]}
    assert by_name["Bureau"]["auth"] is True and by_name["Hal"]["auth"] is False
    assert by_name["Bureau"]["rp"] == "printers/Bureau" and by_name["Bureau"]["duplex"] is True

    # Beheer: stand, poorten, printers
    body = (await client.get(ADM, headers=headers)).json()
    assert body["status"]["cups"] is True and body["status"]["listening"]["raw:Hal"] == 9105
    assert [p["name"] for p in body["printers"]] == ["Bureau", "Hal"]
    assert any(u["email"] == ADMIN["email"] for u in body["users"])

    # Fouten zegt Beheer meteen
    r = await client.put(
        f"{ADM}/printers/Nieuw",
        headers=headers,
        json={"name": "Nieuw", "uri": "socket://h", "driver": "raw", "raw_port": 9105},
    )
    assert r.status_code == 422 and "9105" in r.json()["detail"]["message"]
    r = await client.put(
        f"{ADM}/printers/Nieuw",
        headers=headers,
        json={"name": "Nieuw", "uri": "socket://h", "driver": f"upload:{'a' * 64}"},
    )
    assert r.status_code == 422

    # Een eigen PPD uploaden en gebruiken: de inhoud gaat mee naar CUPS
    ppd = b'*PPD-Adobe: "4.3"\n*ModelName: "Eigen Laser"\n*NickName: "Eigen Laser v1"\n'
    r = await client.post(f"{ADM}/ppd", headers=headers, files={"file": ("x.ppd", ppd)})
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "Eigen Laser v1"
    await put_printer(client, headers, name="Eigen", driver=r.json()["driver"])
    await until(lambda: cups.printers.get("Eigen", {}).get("ppd_file") == ppd)
    r = await client.post(f"{ADM}/ppd", headers=headers, files={"file": ("x.ppd", b"geen ppd")})
    assert r.status_code == 422

    # Drivers zoeken
    r = await client.get(f"{ADM}/drivers", headers=headers, params={"q": "brother hl-l2350"})
    assert [d["driver"] for d in r.json()] == ["ppd:lsb/usr/brlaser/br2350.ppd"]

    # Hernoemen en weghalen: CUPS volgt
    hal = next(p for p in body["printers"] if p["name"] == "Hal")
    r = await client.put(f"{ADM}/printers/Hal", headers=headers, json={**hal, "name": "Gang"})
    assert r.status_code == 200, r.text
    assert (await client.delete(f"{ADM}/printers/Eigen", headers=headers)).status_code == 204
    await until(lambda: set(cups.printers) == {"Bureau", "Gang"})
    await until(
        lambda: "raw:Gang" in serve.STATUS.listening and "raw:Hal" not in serve.STATUS.listening
    )

    # Weg uit CUPS (nieuwe container): het platform zet hem terug
    cups.printers.pop("Bureau")
    cups.default = None
    await until(lambda: "Bureau" in cups.printers and cups.default == "Bureau")


async def test_zonder_driver_wacht_op_de_ppd_van_cups(client, admin, rt, cups, fast):  # noqa: F811
    """IPP Everywhere: blijft de wachtrij "Local Raw Printer" (printer uit), dan zegt Beheer het
    en probeert het platform het later opnieuw."""
    headers, _ = admin
    await printserver_on(client, headers, rt, cups.folder)
    await put_printer(
        client, headers, name="Mfp", uri="ipp://192.0.2.60/ipp/print", driver="everywhere"
    )
    await until(lambda: cups.printers.get("Mfp", {}).get("ppd") == "everywhere")
    assert serve.STATUS.printer_errors == {}
    cups.printers["Mfp"]["ppd"] = "raw"  # de PPD maken mislukte
    message = await until(lambda: serve.STATUS.printer_errors.get("Mfp"))
    assert "Zonder driver" in message


async def test_ipp_voordeur(client, admin, settings, rt, cups, fast):  # noqa: F811
    headers, _ = admin
    ports = await printserver_on(client, headers, rt, cups.folder)
    await put_printer(client, headers, name="Bureau")
    await put_printer(client, headers, name="Hal", access="lan")
    await put_printer(client, headers, name="Geheim", access="chosen", ipp=True)
    await put_printer(client, headers, name="Zonder", ipp=False)
    await until(lambda: {"Bureau", "Hal", "Geheim", "Zonder"} <= set(cups.printers))
    base = f"http://127.0.0.1:{ports['ipp_port']}"
    uri = f"ipp://127.0.0.1:{ports['ipp_port']}/printers"
    ctype = {"Content-Type": "application/ipp"}
    auth = (ADMIN["email"], ADMIN["password"])

    async with httpx.AsyncClient(base_url=base, timeout=10) as c:
        # Eigenschappen: voor iedereen, met onze adressen en de manier van inloggen
        a = ipp_answer(
            await c.post(
                "/printers/Bureau",
                headers=ctype,
                content=ipp_request(ipp.GET_PRINTER_ATTRIBUTES, f"{uri}/Bureau"),
            )
        )
        g = a.group(ipp.PRINTER)
        # Eén adres met het schema van de verbinding (libcups plakt er meer aan elkaar)
        assert g.get("printer-uri-supported").texts() == [f"{uri}/Bureau"]
        assert g.get("uri-authentication-supported").texts() == ["basic"]
        assert g.get("uri-security-supported").texts() == ["none"]
        assert [x.name for x in g.attrs].count("media-default") == 1
        assert g.get("media-default").text() == "iso_a4_210x297mm"

        # Een statusvraag (macOS, Windows) vraagt niet naar printer-name: toch gewoon antwoorden,
        # met alleen wat gevraagd is
        a = ipp_answer(
            await c.post(
                "/printers/Bureau",
                headers=ctype,
                content=ipp_request(
                    ipp.GET_PRINTER_ATTRIBUTES,
                    f"{uri}/Bureau",
                    requested_attributes=[
                        ipp.keyword("printer-state"),
                        ipp.keyword("job-template"),
                    ],
                ),
            )
        )
        assert a.code == ipp.OK
        g = a.group(ipp.PRINTER)
        assert g.get("printer-state") is not None
        for name in ("printer-name", "printer-uri-supported", "auth-info-required"):
            assert g.get(name) is None, name

        # Een IPP-versie die we niet spreken: een IPP-status, geen HTTP-fout
        old = ipp.request(ipp.GET_PRINTER_ATTRIBUTES, attrs=[("printer-uri", [ipp.uri(uri)])])
        old.version = (0, 0)
        r = await c.post("/printers/Bureau", headers=ctype, content=old.encode())
        assert r.status_code == 200
        assert ipp.parse(r.content)[0].code == ipp.VERSION_NOT_SUPPORTED
        # CUPS bouwt zijn adressen uit Host: die van het toestel gaat mee
        assert f"127.0.0.1:{ports['ipp_port']}" in cups.hosts

        # Printen: zonder login 401, met login als die gebruiker (wat de client zegt telt niet)
        job = (
            ipp_request(
                ipp.PRINT_JOB,
                f"{uri}/Bureau",
                user="valse-naam",
                document_format=[ipp.text("application/pdf", ipp.MIME)],
            )
            + PDF
        )
        r = await c.post("/printers/Bureau", headers=ctype, content=job)
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Basic")
        r = await c.post("/printers/Bureau", headers=ctype, content=job, auth=(auth[0], "fout"))
        assert r.status_code == 401
        a = ipp_answer(await c.post("/printers/Bureau", headers=ctype, content=job, auth=auth))
        assert a.code == ipp.OK and cups.jobs[-1]["user"] == ADMIN["email"]
        assert cups.jobs[-1]["data"] == PDF and cups.jobs[-1]["printer"] == "Bureau"
        # Met de naam ("Jonas") in plaats van het e-mailadres
        a = ipp_answer(
            await c.post(
                "/printers/Bureau", headers=ctype, content=job, auth=("Jonas", ADMIN["password"])
            )
        )
        assert a.code == ipp.OK and cups.jobs[-1]["user"] == ADMIN["email"]

        # Iedereen in het LAN: zonder login, als anoniem@IP; een eigen job-originating-user-name
        # (die vertrouwt CUPS van de socket) zet niemand anders zijn naam op een opdracht
        hal = (
            ipp_request(
                ipp.PRINT_JOB,
                f"{uri}/Hal",
                job_originating_user_name=[ipp.name(ADMIN["email"])],
                job_originating_host_name=[ipp.name("elders")],
            )
            + b"tekst"
        )
        a = ipp_answer(await c.post("/printers/Hal", headers=ctype, content=hal))
        assert a.code == ipp.OK and cups.jobs[-1]["user"] == "anoniem@127.0.0.1"
        assert cups.jobs[-1]["host"] == "127.0.0.1"
        anon_job = cups.jobs[-1]["id"]

        # Onbekend, of IPP uit: bestaat niet; beheer via IPP: geweigerd
        for name in ("Bestaatniet", "Zonder"):
            a = ipp_answer(
                await c.post(
                    f"/printers/{name}",
                    headers=ctype,
                    content=ipp_request(ipp.GET_PRINTER_ATTRIBUTES, f"{uri}/{name}"),
                )
            )
            assert a.code == ipp.NOT_FOUND
        a = ipp_answer(
            await c.post(
                "/admin/",
                headers=ctype,
                auth=auth,
                content=ipp_request(ipp.CUPS_DELETE_PRINTER, f"{uri}/Bureau"),
            )
        )
        assert a.code == ipp.FORBIDDEN and "Bureau" in cups.printers

        # De lijst (CUPS-Get-Printers) toont geen printers zonder IPP
        a = ipp_answer(
            await c.post(
                "/",
                headers=ctype,
                auth=auth,
                content=ipp_request(ipp.CUPS_GET_PRINTERS, "ipp://localhost/"),
            )
        )
        names = [g.get("printer-name").text() for g in ipp.objects(a, ipp.PRINTER)]
        assert set(names) == {"Bureau", "Hal", "Geheim"}

        # Een andere gebruiker: mag niet op "Geheim", niet aan de opdracht van een ander
        other, _ = await login_as(client, headers, "an@example.nl")
        an = ("an@example.nl", "lang-genoeg-1")
        geheim = ipp_request(ipp.PRINT_JOB, f"{uri}/Geheim") + PDF
        a = ipp_answer(await c.post("/printers/Geheim", headers=ctype, content=geheim, auth=an))
        assert a.code == ipp.FORBIDDEN
        cancel = ipp_request(ipp.CANCEL_JOB, "ipp://localhost/", job_id=[ipp.integer(anon_job)])
        a = ipp_answer(await c.post("/jobs/", headers=ctype, content=cancel, auth=an))
        assert a.code == ipp.FORBIDDEN and cups.jobs[anon_job - 1]["state"] == 3
        # Get-Jobs van een gewone gebruiker: alleen de eigen
        get_jobs = ipp_request(ipp.GET_JOBS, "ipp://localhost/", user="wie-dan-ook")
        a = ipp_answer(await c.post("/", headers=ctype, content=get_jobs, auth=an))
        sent = [m for m in cups.seen if m.code == ipp.GET_JOBS][-1]
        assert sent.get("my-jobs").bool() is True
        assert sent.get("requesting-user-name").text() == "an@example.nl"
        assert ipp.objects(a, ipp.JOB) == []

        # Zonder wachtwoord vanaf een gekend IP (Toestellen zonder login): als die gebruiker
        r = await client.put(
            f"/api/v1/admin/plugins/{serve.PLUGIN}/options",
            headers=headers,
            json={
                "values": {
                    **ports,
                    "socket_dir": str(cups.folder),
                    "clients": "127.0.0.1 an@example.nl",
                }
            },
        )
        assert r.status_code == 200, r.text
        await until(lambda: any(e == "an@example.nl" for _, e in _clients()))
        a = ipp_answer(await c.post("/printers/Bureau", headers=ctype, content=job))
        assert a.code == ipp.OK and cups.jobs[-1]["user"] == "an@example.nl"

        # Een pictogram (macOS/iOS) en de startpagina
        r = await c.get("/icons/Bureau.png")
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
        assert (await c.get("/icons/Zonder.png")).status_code == 404
        assert (await c.get("/")).status_code == 200

    # ipps op dezelfde poort (TLS herkend aan de eerste byte)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    async with httpx.AsyncClient(
        base_url=f"https://127.0.0.1:{ports['ipp_port']}", verify=ctx, timeout=10
    ) as c:
        a = ipp_answer(
            await c.post(
                "/printers/Hal",
                headers=ctype,
                content=ipp_request(ipp.GET_PRINTER_ATTRIBUTES, f"{uri}/Hal"),
            )
        )
        g = a.group(ipp.PRINTER)
        assert g.get("printer-uri-supported").texts() == [
            f"ipps://127.0.0.1:{ports['ipp_port']}/printers/Hal"
        ]
        assert g.get("uri-authentication-supported").texts() == ["none"]
        assert g.get("uri-security-supported").texts() == ["tls"]


def _json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _clients() -> list:
    run = serve.RUNNING
    return config.parse_clients(str(run.options.get("clients") or "")) if run else []


async def lpd_job(port: int, queue: str, data: bytes, control: str) -> list[bytes]:
    """Eén opdracht via LPD zoals lpr; geeft de antwoorden (één byte per stap)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    acks = []
    try:
        writer.write(b"\x02" + queue.encode() + b"\n")
        await writer.drain()
        acks.append(await reader.read(1))
        if acks[-1] != b"\0":
            return acks
        ctl = control.encode()
        writer.write(b"\x02%d cfA001host\n" % len(ctl))
        await writer.drain()
        acks.append(await reader.read(1))
        writer.write(ctl + b"\0")
        await writer.drain()
        acks.append(await reader.read(1))
        writer.write(b"\x03%d dfA001host\n" % len(data))
        await writer.drain()
        acks.append(await reader.read(1))
        writer.write(data + b"\0")
        await writer.drain()
        acks.append(await reader.read(1))
    finally:
        writer.close()
    return acks


async def test_lpd_en_raw(client, admin, rt, cups, fast):  # noqa: F811
    headers, _ = admin
    ports = await printserver_on(client, headers, rt, cups.folder)
    await put_printer(client, headers, name="Hal", access="lan", lpd=True, raw_port=9107)
    await put_printer(client, headers, name="Bureau", lpd=True)
    await until(lambda: {"Hal", "Bureau"} <= set(cups.printers))
    await until(lambda: "raw:Hal" in serve.STATUS.listening)
    raw_port = 9107

    control = "Hhost\nPjan\nJBrief aan oma\nldfA001host\nNbrief.txt\n"
    acks = await lpd_job(ports["lpd_port"], "Hal", b"\x1bE PCL \x1bE", control)
    assert acks == [b"\0"] * 5
    job = await until(lambda: cups.jobs and cups.jobs[-1])
    assert job["printer"] == "Hal" and job["user"] == "anoniem@127.0.0.1"
    assert job["name"] == "Brief aan oma" and job["format"] == "application/vnd.cups-raw"
    assert job["data"] == b"\x1bE PCL \x1bE"

    # Een printer met login: alleen een IP uit "Toestellen zonder login"
    assert (await lpd_job(ports["lpd_port"], "Bureau", b"x", "fdfA001host\n"))[0] != b"\0"
    assert (await lpd_job(ports["lpd_port"], "Bestaatniet", b"x", "fdfA001host\n"))[0] != b"\0"
    r = await client.put(
        f"/api/v1/admin/plugins/{serve.PLUGIN}/options",
        headers=headers,
        json={
            "values": {
                **ports,
                "socket_dir": str(cups.folder),
                "clients": f"127.0.0.0/8 {ADMIN['email']}",
            }
        },
    )
    assert r.status_code == 200
    await until(lambda: _clients())
    count = len(cups.jobs)
    assert await lpd_job(ports["lpd_port"], "Bureau", PDF, "fdfA001host\n") == [b"\0"] * 5
    job = await until(lambda: len(cups.jobs) > count and cups.jobs[-1])
    assert job["user"] == ADMIN["email"] and job["format"] == "application/octet-stream"

    # Raw (9100-stijl): alles wat binnenkomt tot de verbinding dicht gaat
    count = len(cups.jobs)
    reader, writer = await asyncio.open_connection("127.0.0.1", raw_port)
    writer.write(b"%!PS\n" + b"x" * 300_000)
    await writer.drain()
    writer.close()
    job = await until(lambda: len(cups.jobs) > count and cups.jobs[-1])
    assert job["printer"] == "Hal" and len(job["data"]) == 300_005


async def test_printen_uit_bestanden_en_opdrachten(client, admin, rt, cups, fast):  # noqa: F811
    headers, _ = admin
    await printserver_on(client, headers, rt, cups.folder)
    await put_printer(client, headers, name="Bureau")
    await put_printer(client, headers, name="Geheim", access="chosen")
    await until(lambda: {"Bureau", "Geheim"} <= set(cups.printers))
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()

    async def upload(name: str, data: bytes) -> str:
        r = await client.put(
            f"/api/v1/files/{me['root_id']}/upload",
            params={"name": name},
            content=data,
            headers=headers,
        )
        assert r.status_code == 201, r.text
        return r.json()["id"]

    pdf = await upload("brief.pdf", PDF)
    r = await client.post(
        f"{USR}/print",
        headers=headers,
        json={
            "node_id": pdf,
            "printer": "Bureau",
            "copies": 2,
            "sides": "two-sided-long-edge",
            "pages": "1-2,4",
        },
    )
    assert r.status_code == 200, r.text
    job = cups.jobs[-1]
    assert job["id"] == r.json()["job"] and job["data"] == PDF and job["name"] == "brief.pdf"
    assert job["format"] == "application/pdf" and job["user"] == ADMIN["email"]
    assert ipp.Attr("copies", job["options"]["copies"]).int() == 2
    assert "page-ranges" in job["options"] and "sides" in job["options"]

    zipped = await upload("map.zip", b"PK\x03\x04zip")
    r = await client.post(
        f"{USR}/print", headers=headers, json={"node_id": zipped, "printer": "Bureau"}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_printable"

    # De lijst: adressen voor toestellen
    body = (await client.get(USR, headers=headers)).json()
    bureau = next(p for p in body["printers"] if p["name"] == "Bureau")
    assert bureau["urls"]["ipp"].startswith("ipp://192.0.2.10:") and bureau["needs_login"]

    # Een gewone gebruiker: ziet "Geheim" niet, kan niet printen op wat van een ander is
    other, _ = await login_as(client, headers, "an@example.nl")
    body = (await client.get(USR, headers=other)).json()
    assert [p["name"] for p in body["printers"]] == ["Bureau"]
    r = await client.post(f"{USR}/print", headers=other, json={"node_id": pdf, "printer": "Bureau"})
    assert r.status_code in (403, 404)  # niet zijn bestand

    # Opdrachten: eigen lijst, annuleren; een ander mag niet annuleren
    mine = (await client.get(f"{USR}/jobs", headers=headers)).json()
    assert [j["id"] for j in mine] == [job["id"]] and mine[0]["mine"] is True
    assert (await client.get(f"{USR}/jobs", headers=other)).json() == []
    assert (await client.delete(f"{USR}/jobs/{job['id']}", headers=other)).status_code == 403
    assert (await client.delete(f"{USR}/jobs/{job['id']}", headers=headers)).status_code == 204
    assert cups.jobs[-1]["state"] == 7
    done = (await client.get(f"{USR}/jobs", headers=headers, params={"done": True})).json()
    assert [j["state"] for j in done] == ["canceled"]

    # Testpagina (een PDF van het platform zelf)
    r = await client.post(f"{ADM}/printers/Bureau/test", headers=headers)
    assert r.status_code == 200, r.text
    assert cups.jobs[-1]["data"].startswith(b"%PDF-") and cups.jobs[-1]["name"] == "Testpagina"


async def test_printen_via_smb(client, admin, settings, rt, cups, fast):  # noqa: F811
    """Een print-share (Linux/macOS met smb://, Windows met een lokale poort \\\\server\\naam):
    wat erin geschreven wordt, is een opdracht. Wie geen NAS-toegang heeft, ziet alleen printers."""
    smbclient = pytest.importorskip("smbclient")
    from app.nas import smb
    from tests.test_nas_smb import app_password, smb_on

    headers, _ = admin
    await printserver_on(client, headers, rt, cups.folder)
    await put_printer(client, headers, name="Bureau", smb=True)
    await put_printer(client, headers, name="Alleenipp")
    await until(lambda: {"Bureau", "Alleenipp"} <= set(cups.printers))
    await smb_on(client, headers)
    await rt.refresh()
    login, password = await app_password(client, headers)
    port = free_port()
    listener, server = await smb.start(settings, port, "127.0.0.1")

    def session() -> dict:
        smbclient.reset_connection_cache()
        smbclient.register_session(
            "127.0.0.1",
            username=login,
            password=password,
            port=port,
            auth_protocol="ntlm",
            require_signing=True,
        )
        out: dict = {}
        with smbclient.open_file(r"\\127.0.0.1\Bureau\opdracht.ps", mode="wb", port=port) as f:
            f.write(b"%!PS-Adobe-3.0\n" + b"y" * 200_000)
        for share in ("Alleenipp", "platform"):
            try:
                smbclient.listdir(rf"\\127.0.0.1\{share}", port=port)
                out[share] = "open"
            except Exception as e:
                out[share] = type(e).__name__
        return out

    try:
        out = await anyio.to_thread.run_sync(session)
        job = await until(lambda: cups.jobs and cups.jobs[-1])
        assert job["printer"] == "Bureau" and job["user"] == ADMIN["email"]
        assert job["data"].startswith(b"%!PS-Adobe-3.0") and len(job["data"]) == 200_015
        assert out["Alleenipp"] != "open" and out["platform"] != "open"
    finally:
        await anyio.to_thread.run_sync(smbclient.reset_connection_cache)
        await smb.stop(listener, server)
