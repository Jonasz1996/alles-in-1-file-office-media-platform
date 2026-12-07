"""OPNsense (plugin opnsense, routers/opnsense.py, app/opnsense/*): tegen een nagemaakte OPNsense
(API met sleutel en geheim, en de webinterface met login, CSRF en diag_backup.php): verbinding,
versies nemen (zelfde config = geen nieuwe), versleuteld bewaren, vergelijken, inlezen (ook
versleuteld, ook uit Bestanden), opruimen met vastzetten, terugzetten via de API en via de
webinterface, de geplande taak met een melding bij een fout; alleen beheerders; plugin uit = 404."""

from __future__ import annotations

import base64
import hashlib
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select

from app.db import Base, get_engine
from app.main import app
from app.models import Notification, OpnsenseBackup
from app.opnsense import backup, config
from app.opnsense import client as opn
from app.plugins import catalog, runtime
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/opnsense"
KEY, SECRET = "sleutel-123", "geheim-456"
CSRF_KEY, CSRF = "Ab12Cd34Ef56Gh78", "tok3n-Zz99Yy88Xx77"


def cfg(host: str = "fw", when: str = "1765100000.1234", extra: str = "") -> bytes:
    return (
        '<?xml version="1.0"?>\n<opnsense>\n  <system>\n'
        f"    <hostname>{host}</hostname>\n    <domain>thuis.lan</domain>\n"
        "    <user><name>root</name><password>$2y$10$hash</password></user>\n"
        f"  </system>\n{extra}  <revision>\n    <username>root@10.0.0.2</username>\n"
        f"    <time>{when}</time>\n"
        "    <description>/firewall_rules.php made changes</description>\n"
        "  </revision>\n</opnsense>\n"
    ).encode()


class Fake:
    """Een nagemaakte OPNsense: wat hij nu als config heeft, zijn eigen geschiedenis, en wat
    er gevraagd werd."""

    def __init__(self) -> None:
        self.current = cfg()
        self.history: list[bytes] = [self.current]
        self.down = False
        self.status: int | None = None
        self.reverted: list[str] = []
        self.rebooted = 0
        self.uploads: list[dict] = []
        self.calls: list[str] = []

    def set(self, data: bytes) -> None:
        self.current = data
        self.history.append(data)

    def _auth(self, request: httpx.Request) -> bool:
        want = "Basic " + base64.b64encode(f"{KEY}:{SECRET}".encode()).decode()
        return request.headers.get("authorization") == want

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append(f"{request.method} {path}")
        if self.down:
            raise httpx.ConnectError("geweigerd", request=request)
        if path.startswith("/api/"):
            if not self._auth(request):
                return httpx.Response(401, json={"status": 401, "message": "Authentication Failed"})
            if self.status:
                return httpx.Response(self.status, json={"status": self.status})
            return self.api(request, path)
        return self.gui(request, path)

    def _time(self, data: bytes) -> str:
        return config.info(data).revision_time

    def api(self, request: httpx.Request, path: str) -> httpx.Response:
        if path == "/api/core/backup/providers":
            return httpx.Response(200, json={"items": {"this": {"description": "This Firewall"}}})
        if path == "/api/core/backup/download/this":
            return httpx.Response(200, content=self.current)
        if path == "/api/core/backup/backups/this":
            items = [
                {"time": self._time(d), "id": f"config-{self._time(d)}.xml", "description": "x"}
                for d in reversed(self.history)
            ]
            return httpx.Response(200, json={"items": items})
        m = re.fullmatch(r"/api/core/backup/revert_backup/(.+)", path)
        if m and request.method == "POST":
            for d in self.history:
                if f"config-{self._time(d)}.xml" == m.group(1):
                    self.reverted.append(m.group(1))
                    self.set(d.replace(b"<time>", b"<time>9"))
                    return httpx.Response(200, json={"status": "reverted"})
            return httpx.Response(200, json={"status": "not_found"})
        if path == "/api/core/system/reboot" and request.method == "POST":
            self.rebooted += 1
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404, json={"errorMessage": "Endpoint not found"})

    def _page(self, body: str) -> str:
        return (
            "<html><head><script>$.ajaxSetup({'beforeSend': function(xhr) {"
            f'xhr.setRequestHeader("X-CSRFToken", "{CSRF}" );}}}});</script></head><body>'
            f'<form method="post"><input type="hidden" name="{CSRF_KEY}" value="{CSRF}" '
            f'autocomplete="new-password" />{body}</form></body></html>'
        )

    def gui(self, request: httpx.Request, path: str) -> httpx.Response:
        cookie = request.headers.get("cookie", "")
        logged_in = "PHPSESSID=ingelogd" in cookie
        login = self._page('<input name="usernamefld"/><input name="passwordfld"/>')
        if request.method == "POST":
            body = request.content.decode("latin-1")
            if f'name="{CSRF_KEY}"' not in body and f"{CSRF_KEY}={CSRF}" not in body:
                return httpx.Response(403, text="CSRF check failed")
        if path == "/" and request.method == "GET":
            return httpx.Response(
                200, text=login, headers={"set-cookie": "PHPSESSID=anoniem; path=/"}
            )
        if path == "/" and request.method == "POST":
            form = dict(x.split("=", 1) for x in request.content.decode().split("&"))
            if form.get("usernamefld") == "root" and form.get("passwordfld") == "opnsense":
                return httpx.Response(
                    302,
                    headers={"location": "/index.php", "set-cookie": "PHPSESSID=ingelogd; path=/"},
                )
            return httpx.Response(200, text=login)
        if path == "/diag_backup.php":
            if not logged_in:
                return httpx.Response(200, text=login)
            if request.method == "GET":
                return httpx.Response(200, text=self._page('<input name="conffile" type="file"/>'))
            body = request.content
            start = body.index(b"<?xml")
            end = body.index(b"</opnsense>") + len(b"</opnsense>\n")
            self.uploads.append(
                {
                    "xml": body[start:end],
                    "reboot": b'name="rebootafterrestore"' in body,
                    "console": b'name="keepconsole"' in body,
                    "flush": b'name="flush_history"' in body,
                }
            )
            self.set(body[start:end])
            msg = "The configuration has been restored. The system is rebooting now."
            return httpx.Response(
                200,
                text=self._page(
                    '<div class="col-xs-12">\n  <div class="alert alert-info" role="alert">\n'
                    f'    \n    <div style="margin-top: 8px;">{msg}</div>\n  </div>\n</div>'
                ),
            )
        return httpx.Response(404, text="niet gevonden")


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(opn, "_transport", httpx.MockTransport(f))
    return f


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def configure(http, headers, **extra) -> None:
    values = {"url": "https://fw.thuis.lan", "api_key": KEY, "api_secret": SECRET, **extra}
    r = await http.put(
        "/api/v1/admin/plugins/opnsense/options", json={"values": values}, headers=headers
    )
    assert r.status_code == 200, r.text


def code(r) -> str:
    return r.json()["detail"]["code"]


async def test_migratie_gelijk_aan_het_model(settings):
    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if "opnsense_" in repr(c)] == []


def test_in_de_catalogus():
    p = catalog.by_id()["opnsense"]
    assert p.builtin and p.default_on and p.migrations == ("0055",)
    assert p.tasks == ("app.opnsense.backup:loop",)
    assert {o.key for o in p.options} >= {"url", "api_key", "api_secret", "interval_hours"}
    assert next(o for o in p.options if o.key == "api_secret").kind == "secret"


async def test_alleen_voor_beheerders_en_eerst_instellen(client, admin, settings, rt, fake):
    headers, _ = admin
    r = await client.get(f"{API}/status", headers=headers)
    assert r.status_code == 200 and r.json()["configured"] is False
    r = await client.post(f"{API}/backup", headers=headers)
    assert r.status_code == 409 and code(r) == "opnsense_not_configured"
    async with maker(settings)() as session:
        await create_user(session, "ines@example.com", display_name="Ines")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "ines@example.com", "password": PASSWORD}
    )
    ines = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(f"{API}/status", headers=ines)).status_code == 403
    assert (await client.get(f"{API}/versions", headers=ines)).status_code == 403
    assert fake.calls == []


async def test_versies_nemen_bewaren_en_vergelijken(client, admin, settings, rt, fake):
    headers, _ = admin
    await configure(client, headers)
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 200 and r.json() == {"ok": True}

    r = await client.post(f"{API}/backup", headers=headers)
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["new"] is True
    v = first["version"]
    assert v["hostname"] == "fw.thuis.lan" and v["source"] == "manual"
    assert v["revision_user"] == "root@10.0.0.2"
    assert v["revision_at"].startswith("2025-12-07")
    # Ongewijzigd: geen nieuwe versie
    again = (await client.post(f"{API}/backup", headers=headers)).json()
    assert again["new"] is False and again["version"]["id"] == v["id"]

    fake.set(cfg(host="fw2", when="1765200000.5"))
    second = (await client.post(f"{API}/backup", headers=headers)).json()
    assert second["new"] is True
    items = (await client.get(f"{API}/versions", headers=headers)).json()["items"]
    assert [i["id"] for i in items] == [second["version"]["id"], v["id"]]

    # De download is precies wat OPNsense gaf, met de naam zoals OPNsense ze geeft
    r = await client.get(f"{API}/versions/{v['id']}/download", headers=headers)
    assert r.status_code == 200 and r.content == cfg()
    assert re.search(
        r'filename="config-fw\.thuis\.lan-\d{14}\.xml"', r.headers["content-disposition"]
    )

    # Versleuteld in de database: niets van de config leesbaar
    async with maker(settings)() as session:
        raw = await session.scalar(
            select(OpnsenseBackup.content).where(OpnsenseBackup.hostname == "fw.thuis.lan")
        )
    assert b"fw" not in raw and b"$2y$" not in raw and b"opnsense" not in raw

    # Vergelijken met de versie ervoor
    d = (await client.get(f"{API}/versions/{second['version']['id']}/diff", headers=headers)).json()
    assert d["from"]["id"] == v["id"] and d["to"]["id"] == second["version"]["id"]
    assert "-    <hostname>fw</hostname>" in d["lines"]
    assert "+    <hostname>fw2</hostname>" in d["lines"]
    assert d["added"] == 2 and d["removed"] == 2
    # De oudste heeft niets ervoor; met ?with= kan het ook andersom
    d0 = (await client.get(f"{API}/versions/{v['id']}/diff", headers=headers)).json()
    assert d0["from"] is None and d0["lines"] == []
    d1 = (
        await client.get(
            f"{API}/versions/{v['id']}/diff",
            params={"with": second["version"]["id"]},
            headers=headers,
        )
    ).json()
    assert d1["from"]["id"] == v["id"] and d1["added"] == 2

    status = (await client.get(f"{API}/status", headers=headers)).json()
    assert status["configured"] and status["count"] == 2 and status["hostname"] == "fw2.thuis.lan"
    assert status["last_error"] is None and status["last_ok_at"]
    assert status["next_run_at"]  # standaard elke 24 uur


async def test_fouten_van_opnsense(client, admin, settings, rt, fake):
    headers, _ = admin
    await configure(client, headers, api_secret="fout")
    r = await client.post(f"{API}/test", headers=headers)
    assert r.status_code == 502 and code(r) == "opnsense_auth"
    await configure(client, headers, api_secret=SECRET)
    fake.status = 403
    r = await client.post(f"{API}/backup", headers=headers)
    assert code(r) == "opnsense_forbidden"
    assert r.json()["detail"]["params"]["right"] == opn.HISTORY
    fake.status = None
    fake.down = True
    r = await client.post(f"{API}/backup", headers=headers)
    assert code(r) == "opnsense_unreachable"
    fake.down = False
    fake.set(b"<html>geen config</html>")
    r = await client.post(f"{API}/backup", headers=headers)
    assert code(r) == "opnsense_bad_response"
    status = (await client.get(f"{API}/status", headers=headers)).json()
    assert status["last_error_code"] == "opnsense_bad_response" and status["count"] == 0


async def test_een_oudere_opnsense_met_os_api_backup(
    client, admin, settings, rt, fake, monkeypatch
):
    headers, _ = admin
    await configure(client, headers)
    real = fake.api

    def old(request, path):
        if path == "/api/core/backup/download/this":
            return httpx.Response(404, json={"errorMessage": "Endpoint not found"})
        if path == "/api/backup/backup/download":
            return httpx.Response(200, content=fake.current)
        return real(request, path)

    monkeypatch.setattr(fake, "api", old)
    r = await client.post(f"{API}/backup", headers=headers)
    assert r.status_code == 200 and r.json()["new"] is True


async def test_inlezen_ook_versleuteld_en_uit_bestanden(client, admin, settings, rt, fake):
    headers, _ = admin
    plain = cfg(host="oud", when="1700000000")
    r = await client.post(
        f"{API}/import", files={"file": ("config.xml", plain, "text/xml")}, headers=headers
    )
    assert r.status_code == 201, r.text
    v = r.json()["version"]
    assert v["source"] == "import" and v["hostname"] == "oud.thuis.lan"

    sealed = config.encrypt(cfg(host="geheim", when="1700000001"), "wachtwoord")
    assert sealed.startswith(b"---- BEGIN config.xml ----\n")
    r = await client.post(f"{API}/import", files={"file": ("c.xml", sealed)}, headers=headers)
    assert r.status_code == 422 and code(r) == "opnsense_encrypted"
    r = await client.post(
        f"{API}/import",
        files={"file": ("c.xml", sealed)},
        data={"password": "fout"},
        headers=headers,
    )
    assert r.status_code == 422 and code(r) == "opnsense_password"
    r = await client.post(
        f"{API}/import",
        files={"file": ("c.xml", sealed)},
        data={"password": "wachtwoord", "note": "van de oude doos"},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["version"]["note"] == "van de oude doos"

    for bad in (
        b"<?xml version='1.0'?><pfsense><system/></pfsense>",
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><opnsense>&a;</opnsense>',
        b"gewoon tekst",
    ):
        r = await client.post(f"{API}/import", files={"file": ("x.xml", bad)}, headers=headers)
        assert r.status_code == 422 and code(r) == "opnsense_invalid", bad

    # Naar Bestanden (versleuteld) en terug inlezen: dezelfde config = dezelfde versie
    r = await client.post(
        f"{API}/versions/{v['id']}/bestanden", json={"password": "pw"}, headers=headers
    )
    assert r.status_code == 201, r.text
    node = r.json()
    assert re.fullmatch(r"config-oud\.thuis\.lan-\d{14}\.xml", node["name"])
    r = await client.get(f"/api/v1/files/{node['id']}/content", headers=headers)
    assert r.content.startswith(b"---- BEGIN config.xml ----")
    r = await client.post(
        f"{API}/import/bestand", json={"file_id": node["id"], "password": "pw"}, headers=headers
    )
    assert r.status_code == 201 and r.json() == {"version": v, "new": False}


def test_versleuteling_zoals_opnsense():
    xml = cfg()
    assert config.decrypt(config.encrypt(xml, "pw"), "pw") == xml
    # Van vóór 21.7: EVP_BytesToKey met md5, zonder PBKDF2
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    salt = b"12345678"
    material = config._evp_bytes_to_key("md5", b"oud", salt, 48)
    pad = padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(material[:32]), modes.CBC(material[32:])).encryptor()
    ct = enc.update(pad.update(xml) + pad.finalize()) + enc.finalize()
    legacy = (
        "---- BEGIN config.xml ----\nVersion: OPNsense 21.1\nCipher: AES-256-CBC\n"
        "Hash: MD5\n\n" + base64.b64encode(b"Salted__" + salt + ct).decode() + "\n"
        "---- END config.xml ----\n"
    ).encode()
    assert config.decrypt(legacy, "oud") == xml
    with pytest.raises(config.ConfigError) as e:
        config.decrypt(legacy.replace(b"AES-256-CBC", b"BF-CBC"), "oud")
    assert e.value.code == "opnsense_cipher"


@pytest.mark.skipif(shutil.which("openssl") is None, reason="geen openssl")
def test_zelfde_formaat_als_openssl(tmp_path):
    """Wat OPNsense doet (openssl enc -aes-256-cbc -md sha512 -pbkdf2 -iter 100000), in beide
    richtingen."""
    xml = cfg(host="echt")
    (tmp_path / "pass").write_text("Geheim!123")
    (tmp_path / "in.xml").write_bytes(xml)
    base = ["openssl", "enc", "-aes-256-cbc", "-md", "sha512", "-pbkdf2", "-iter", "100000"]
    pw = ["-pass", f"file:{tmp_path / 'pass'}"]
    subprocess.run(
        [*base, "-e", "-in", tmp_path / "in.xml", "-out", tmp_path / "out.enc", *pw], check=True
    )
    body = base64.encodebytes((tmp_path / "out.enc").read_bytes()).decode()
    text = (
        "---- BEGIN config.xml ----\nVersion: OPNsense 25.7\nCipher: AES-256-CBC\n"
        f"PBKDF2: 100000\nHash: SHA512\n\n{body}---- END config.xml ----\n"
    )
    assert config.decrypt(text.encode(), "Geheim!123") == xml
    ours = config.encrypt(xml, "Geheim!123").decode()
    data = "".join(x for x in ours.splitlines() if x and ":" not in x and "----" not in x)
    (tmp_path / "ons.enc").write_bytes(base64.b64decode(data))
    out = subprocess.run(
        [*base, "-d", "-in", tmp_path / "ons.enc", *pw], check=True, capture_output=True
    )
    assert out.stdout == xml


async def test_opruimen_met_vastzetten(client, admin, settings, rt, fake):
    headers, _ = admin
    await configure(client, headers, keep=2)
    ids = []
    for n in range(4):
        fake.set(cfg(host=f"fw{n}", when=f"17651{n}0000"))
        ids.append((await client.post(f"{API}/backup", headers=headers)).json()["version"]["id"])
        if n == 0:
            r = await client.patch(
                f"{API}/versions/{ids[0]}",
                json={"pinned": True, "note": "voor de update"},
                headers=headers,
            )
            assert r.json()["pinned"] is True and r.json()["note"] == "voor de update"
    items = (await client.get(f"{API}/versions", headers=headers)).json()["items"]
    assert [i["id"] for i in items] == [ids[3], ids[2], ids[0]]
    assert (await client.delete(f"{API}/versions/{ids[2]}", headers=headers)).status_code == 204
    assert (
        await client.get(f"{API}/versions/{ids[2]}/download", headers=headers)
    ).status_code == 404


async def test_terugzetten_via_de_api(client, admin, settings, rt, fake):
    headers, _ = admin
    await configure(client, headers)
    v1 = (await client.post(f"{API}/backup", headers=headers)).json()["version"]
    fake.set(cfg(host="nieuw", when="1765300000.25"))
    await client.post(f"{API}/backup", headers=headers)

    r = await client.get(f"{API}/versions/{v1['id']}/restore", headers=headers)
    assert r.json()["api"] == {"possible": True} and r.json()["url"] == "https://fw.thuis.lan"
    r = await client.post(
        f"{API}/versions/{v1['id']}/restore",
        json={"method": "api", "reboot": True},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert fake.reverted == ["config-1765100000.1234.xml"] and fake.rebooted == 1
    assert "herstart" in r.json()["message"]

    # Niet meer in de geschiedenis van OPNsense (die houdt er maar zoveel): alleen via login
    fake.history = [fake.current]
    r = await client.get(f"{API}/versions/{v1['id']}/restore", headers=headers)
    assert r.json()["api"]["possible"] is False
    assert r.json()["api"]["code"] == "opnsense_not_in_history"
    r = await client.post(
        f"{API}/versions/{v1['id']}/restore", json={"method": "api"}, headers=headers
    )
    assert r.status_code == 409 and code(r) == "opnsense_not_in_history"


async def test_volledig_terugzetten_via_de_webinterface(client, admin, settings, rt, fake):
    headers, _ = admin
    plain = cfg(host="nieuwe-doos", when="1600000000")
    v = (
        await client.post(f"{API}/import", files={"file": ("c.xml", plain)}, headers=headers)
    ).json()["version"]
    url = f"{API}/versions/{v['id']}/restore"
    # Zonder ingestelde API: een nieuw geïnstalleerde OPNsense, adres en login bij het terugzetten
    r = await client.post(
        url,
        json={
            "method": "login",
            "url": "https://192.168.1.1",
            "username": "root",
            "password": "fout",
        },
        headers=headers,
    )
    assert r.status_code == 422 and code(r) == "opnsense_login"
    r = await client.post(
        url,
        json={
            "method": "login",
            "url": "https://192.168.1.1",
            "username": "root",
            "password": "opnsense",
            "reboot": False,
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["message"].startswith("The configuration has been restored")
    assert fake.uploads == [{"xml": plain, "reboot": False, "console": True, "flush": False}]
    r = await client.post(url, json={"method": "login", "url": "ftp://x"}, headers=headers)
    assert r.status_code == 422


async def test_geplande_back_up_en_melding_bij_een_fout(client, admin, settings, rt, fake):
    headers, _ = admin
    await configure(client, headers, interval_hours=6)
    assert await backup.run_due(settings) is True
    assert await backup.run_due(settings) is False  # nog niet aan de beurt
    async with maker(settings)() as session:
        rows = list(await session.scalars(select(OpnsenseBackup)))
        assert [r.source for r in rows] == ["auto"]
        # Zes uur later, en OPNsense is weg
        state = await backup.read_state(session)
        old = (datetime.now(UTC) - timedelta(hours=7)).isoformat()
        await backup.write_state(session, **{**state, "last_run_at": old})
    fake.down = True
    assert await backup.run_due(settings) is True
    assert await backup.run_due(settings) is False  # opnieuw na RETRY
    async with maker(settings)() as session:
        notes = list(
            await session.scalars(select(Notification).where(Notification.kind == "backup"))
        )
        assert len(notes) == 1 and notes[0].link == "/opnsense"
        assert notes[0].params["state"] == "failed" and "OPNsense" in notes[0].params["reason"]
        state = await backup.read_state(session)
        assert state["failures"] == 1 and state["last_error_code"] == "opnsense_unreachable"
        # Een tweede fout geeft geen tweede melding; daarna weer gelukt = teller op 0
        await backup.write_state(
            session, last_run_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat()
        )
    assert await backup.run_due(settings) is True
    fake.down = False
    async with maker(settings)() as session:
        await backup.write_state(
            session, last_run_at=(datetime.now(UTC) - timedelta(hours=2)).isoformat()
        )
    assert await backup.run_due(settings) is True
    async with maker(settings)() as session:
        notes = list(
            await session.scalars(select(Notification).where(Notification.kind == "backup"))
        )
        assert len(notes) == 1
        assert (await backup.read_state(session))["failures"] == 0
    # 0 uur = alleen met de hand
    await configure(client, headers, interval_hours=0)
    async with maker(settings)() as session:
        await backup.write_state(session, last_run_at=None)
    assert await backup.run_due(settings) is False


async def test_uit(client, admin, settings, rt, fake):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/opnsense/disable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False
    assert (await client.get(f"{API}/status", headers=headers)).status_code == 404
    await configure(client, headers, interval_hours=1)
    assert await backup.run_due(settings) is False


def test_info_en_naam():
    i = config.info(cfg())
    assert i.hostname == "fw.thuis.lan" and i.revision_time == "1765100000.1234"
    assert i.revision_desc == "/firewall_rules.php made changes"
    assert config.file_name("fw.thuis.lan", datetime(2026, 12, 7, 9, 5, 3)) == (
        "config-fw.thuis.lan-20261207090503.xml"
    )
    assert hashlib.sha256(cfg()).hexdigest() != hashlib.sha256(cfg(when="1")).hexdigest()
    page = (
        '<div class="alert alert-danger" role="alert"><p>The following input errors were '
        "detected:</p><ul><li>Kapot</li></ul></div></div>"
    )
    assert opn._alerts(page) == ("The following input errors were detected: Kapot", "")
