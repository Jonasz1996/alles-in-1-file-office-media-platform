"""Browser (plugin chromium, docs/browser.md): standaard uit; het eigen adres is nooit dat van het
platform; het ticket (alleen beheerders, één keer) en het cookie; alles op het eigen adres gaat
naar de container en nooit naar de API; doorgeven naar een nagemaakte container (koppen heen en
terug, een body, downloads in een sandbox, een 401 van de container wordt 502); uitloggen of
geen beheerder meer sluit de deur; de stand voor /browser."""

from __future__ import annotations

import base64

import httpx
import pytest
from sqlalchemy import update

from app import plugins
from app.certs import HttpsConfig
from app.chromium import gate, host
from app.main import app
from app.models import User
from app.plugins import catalog, runtime
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
API = "/api/v1/chromium"
OWN = "browser.test"
ADDRESS = f"http://{OWN}"
CONTAINER = "http://chromium.lan:3000"
BASIC = "Basic " + base64.b64encode(b"platform:geheim").decode()


class Container:
    """Een nagemaakte container (Selkies): wat hij kreeg, en wat hij antwoordt."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[bytes] = []
        self.answer: tuple[int, list[tuple[str, str]], bytes] | None = None
        self.down = False

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.bodies.append(await request.aread())
        if self.down:
            raise httpx.ConnectError("geweigerd", request=request)
        status, headers, body = self.answer or (200, [("content-type", "text/html")], b"<p>desktop")
        # stream=: zoals een echte verbinding (content= is meteen gelezen en streamt niet)
        return httpx.Response(status, headers=headers, stream=httpx.ByteStream(body))


@pytest.fixture
def container(monkeypatch):
    c = Container()
    monkeypatch.setattr(host, "_transport", httpx.MockTransport(c))
    host.clear()
    yield c
    host.clear()


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def configure(http, headers, **extra) -> None:
    values = {"address": ADDRESS, "url": CONTAINER, "password": "geheim", **extra}
    r = await http.put(
        "/api/v1/admin/plugins/chromium/options", json={"values": values}, headers=headers
    )
    assert r.status_code == 200, r.text
    r = await http.post("/api/v1/admin/plugins/chromium/enable", headers=headers)
    assert r.status_code == 200, r.text


async def enter(http, headers) -> str:
    """Een ticket halen en inwisselen op het eigen adres: de waarde van het cookie."""
    r = await http.post(f"{API}/ticket", headers=headers)
    assert r.status_code == 200, r.text
    url = httpx.URL(r.json()["url"])
    assert (url.scheme, url.host, url.path) == ("http", OWN, "/.platform/enter")
    r = await http.get(url.raw_path.decode(), headers={"host": OWN})
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/" and r.headers["cache-control"] == "no-store"
    cookie = r.headers["set-cookie"]
    for part in ("HttpOnly", "SameSite=Strict", "Path=/", "Max-Age=43200"):
        assert part in cookie
    assert "Domain" not in cookie and "Secure" not in cookie  # http: zonder Secure
    http.cookies.clear()  # de testclient bewaart het anders voor "test"
    return cookie.split(";")[0].split("=", 1)[1]


def at_own(cookie: str | None = None, **extra: str) -> dict[str, str]:
    headers = {"host": OWN, **extra}
    if cookie is not None:
        headers["cookie"] = f"{gate.COOKIE}={cookie}"
    return headers


def code(r) -> str:
    return r.json()["detail"]["code"]


def test_in_de_catalogus():
    p = catalog.by_id()["chromium"]
    assert p.builtin and not p.default_on and not p.migrations and not p.tasks
    assert p.own_host_option == "address"
    assert ("own_host", "app.chromium.host:HOST") in p.hooks
    kinds = {o.key: o.kind for o in p.options}
    assert kinds == {"address": "url", "url": "url", "user": "text", "password": "secret"}


def test_adressen():
    assert host.origin_of("https://Browser.Voorbeeld.be/") == "https://browser.voorbeeld.be"
    assert host.origin_of("http://10.0.0.5:3000") == "http://10.0.0.5:3000"
    for bad in ("", "ftp://x", "https://a/pad", "https://u:p@a", "https://a?x=1", "a:99999"):
        assert host.origin_of(bad) == "", bad
    assert plugins.host_of("https://Browser.Voorbeeld.be:8443/x") == "browser.voorbeeld.be"
    assert plugins.host_of("javascript:alert(1)") == ""


async def test_standaard_uit(client, admin, rt, container):
    headers, _ = admin
    assert (await client.get(API, headers=headers)).status_code == 404
    assert plugins.own_hosts() == {}
    # Ook met een adres: uit is uit, de naam blijft van het platform
    r = await client.put(
        "/api/v1/admin/plugins/chromium/options",
        json={"values": {"address": ADDRESS, "url": CONTAINER}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert plugins.own_hosts() == {}
    r = await client.get("/api/v1/auth/me", headers={**headers, "host": OWN})
    assert r.status_code == 200 and container.requests == []


async def test_het_eigen_adres_is_nooit_dat_van_het_platform(client, admin, rt, certs):
    headers, _ = admin
    for address in ("http://test", "https://TEST:8443"):  # de testclient werkt op Host "test"
        r = await client.put(
            "/api/v1/admin/plugins/chromium/options",
            json={"values": {"address": address}},
            headers=headers,
        )
        assert r.status_code == 422 and code(r) == "own_host_is_platform", r.text
    certs.config = HttpsConfig(domain="platform.voorbeeld.be")
    r = await client.put(
        "/api/v1/admin/plugins/chromium/options",
        json={"values": {"address": "https://platform.voorbeeld.be"}},
        headers=headers,
    )
    assert r.status_code == 422 and code(r) == "own_host_is_platform"


async def test_alleen_beheerders_en_eerst_instellen(client, admin, settings, rt, container):
    headers, _ = admin
    r = await client.post("/api/v1/admin/plugins/chromium/enable", headers=headers)
    assert r.status_code == 200
    assert (await client.get(API, headers=headers)).json() == {"address": "", "state": "unset"}
    r = await client.post(f"{API}/ticket", headers=headers)
    assert r.status_code == 409 and code(r) == "chromium_not_configured"
    async with maker(settings)() as session:
        await create_user(session, "ines@example.com", display_name="Ines")
        await session.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "ines@example.com", "password": PASSWORD}
    )
    ines = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert (await client.get(API, headers=ines)).status_code == 403
    assert (await client.post(f"{API}/ticket", headers=ines)).status_code == 403
    assert container.requests == []


async def test_ticket_cookie_en_doorgeven(client, admin, rt, container):
    headers, _ = admin
    await configure(client, headers)
    assert set(plugins.own_hosts()) == {OWN}
    # Zonder cookie: een pagina van het platform, niets naar de container
    r = await client.get("/", headers=at_own())
    assert r.status_code == 401 and "via het platform" in r.text
    assert r.headers["content-security-policy"].startswith("default-src 'none'")
    assert (await client.get("/", headers=at_own("rommel"))).status_code == 401
    assert container.requests == []

    r = await client.post(f"{API}/ticket", headers=headers)
    path = httpx.URL(r.json()["url"]).raw_path.decode()
    assert (await client.get(path, headers=at_own())).status_code == 303
    client.cookies.clear()
    again = await client.get(path, headers=at_own())
    assert again.status_code == 403 and "al gebruikt" in again.text  # één keer
    assert (await client.post(path, headers=at_own())).status_code == 405
    assert (await client.get("/.platform/enter?t=nep", headers=at_own())).status_code == 403

    cookie = await enter(client, headers)
    r = await client.get(
        "/?x=1",
        headers=at_own(
            cookie,
            authorization="Basic aGFjazpoYWNr",
            **{"x-forwarded-for": "6.6.6.6", "accept-language": "nl-BE"},
        ),
    )
    assert r.status_code == 200 and r.text == "<p>desktop"
    sent = container.requests[-1]
    assert str(sent.url) == f"{CONTAINER}/?x=1"
    assert sent.headers["host"] == OWN
    assert sent.headers["authorization"] == BASIC  # die van de opties, nooit die van de browser
    assert sent.headers["x-forwarded-host"] == OWN
    assert sent.headers["x-forwarded-proto"] == "http"
    assert sent.headers["x-forwarded-for"] == "127.0.0.1"  # de client zoals het platform hem ziet
    assert sent.headers["accept-language"] == "nl-BE"
    assert "cookie" not in sent.headers


async def test_alles_op_het_eigen_adres_gaat_naar_de_container(client, admin, rt, container):
    headers, _ = admin
    await configure(client, headers)
    cookie = await enter(client, headers)
    # De API van het platform bestaat hier niet: ook /api/... gaat naar de container
    r = await client.get("/api/v1/auth/me", headers={**at_own(cookie), **headers})
    assert r.status_code == 200 and r.text == "<p>desktop"
    assert container.requests[-1].url.path == "/api/v1/auth/me"
    assert container.requests[-1].headers["authorization"] == BASIC  # nooit het access-token
    # Zonder cookie ook geen API: de pagina
    r = await client.get("/api/v1/auth/me", headers={**at_own(), **headers})
    assert r.status_code == 401 and "text/html" in r.headers["content-type"]
    # Op het adres van het platform blijft alles van het platform
    r = await client.get("/api/v1/auth/me", headers=headers)
    assert r.status_code == 200 and r.json()["email"] == "jonas@example.nl"


async def test_een_body_en_de_methode(client, admin, rt, container):
    headers, _ = admin
    await configure(client, headers)
    cookie = await enter(client, headers)
    data = bytes(range(256)) * 300
    r = await client.post(
        "/upload?id=7", content=data, headers=at_own(cookie, **{"x-upload-id": "u1"})
    )
    assert r.status_code == 200
    sent = container.requests[-1]
    assert sent.method == "POST" and sent.url.query == b"id=7"
    assert container.bodies[-1] == data
    assert sent.headers["content-length"] == str(len(data))
    assert sent.headers["x-upload-id"] == "u1"
    r = await client.put("/file-manager/mkdir", content=b"", headers=at_own(cookie))
    assert container.requests[-1].method == "PUT" and container.bodies[-1] == b""


async def test_koppen_terug(client, admin, rt, container):
    headers, _ = admin
    await configure(client, headers)
    cookie = await enter(client, headers)
    container.answer = (
        200,
        [
            ("content-type", "text/html"),
            ("set-cookie", "theme=dark; Path=/"),
            ("set-cookie", "stiekem=1; Domain=test; Path=/"),
            ("set-cookie", f"{gate.COOKIE}=vals; Path=/"),
            ("clear-site-data", '"cookies"'),
            ("alt-svc", 'h3=":443"'),
            ("strict-transport-security", "max-age=1; includeSubDomains"),
            ("report-to", "{}"),
            ("www-authenticate", "Basic"),
            ("server", "selkies"),
            ("content-security-policy", "frame-ancestors 'self'"),
            ("x-upload-offset", "12"),
        ],
        b"ok",
    )
    r = await client.get("/", headers=at_own(cookie))
    assert r.status_code == 200
    assert r.headers.get_list("set-cookie") == ["theme=dark; Path=/"]
    for gone in ("clear-site-data", "alt-svc", "strict-transport-security", "report-to"):
        assert gone not in r.headers
    assert "www-authenticate" not in r.headers and "server" not in r.headers
    assert r.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert r.headers["x-upload-offset"] == "12"
    assert r.headers["x-content-type-options"] == "nosniff"  # Edge geldt ook hier

    # Een Location naar het eigen adres of naar de container wordt een pad
    for location, want in (
        (f"http://{OWN}/files/", "/files/"),
        (f"{CONTAINER}/a?b=1#c", "/a?b=1#c"),
        ("https://elders.be/x", "https://elders.be/x"),
        ("/al-een-pad", "/al-een-pad"),
    ):
        container.answer = (302, [("location", location)], b"")
        r = await client.get("/files", headers=at_own(cookie))
        assert r.status_code == 302 and r.headers["location"] == want

    # Downloads: nooit een pagina op het eigen adres
    container.answer = (200, [("content-type", "text/html")], b"<script>alert(1)</script>")
    for path in ("/files/Downloads/x.html", "/api/files/Downloads/x.html"):
        r = await client.get(path, headers=at_own(cookie))
        assert r.headers["content-security-policy"] == "sandbox"
        assert r.headers["content-disposition"] == "attachment"
    container.answer = (200, [("content-disposition", 'attachment; filename="a.pdf"')], b"%PDF")
    r = await client.get("/api/files/a.pdf", headers=at_own(cookie))
    assert r.headers["content-disposition"] == 'attachment; filename="a.pdf"'
    container.answer = (200, [("content-type", "text/html")], b"<table id=list>")
    r = await client.get("/api/files/Downloads/", headers=at_own(cookie))  # een map: de lijst
    assert "content-disposition" not in r.headers
    assert r.headers.get("content-security-policy") != "sandbox"


async def test_fouten_van_de_container(client, admin, rt, container):
    headers, _ = admin
    await configure(client, headers)
    cookie = await enter(client, headers)
    container.answer = (401, [("www-authenticate", 'Basic realm="Selkies"')], b"")
    r = await client.get("/", headers=at_own(cookie))
    assert r.status_code == 502 and "wachtwoord" in r.text
    assert "www-authenticate" not in r.headers
    container.answer = None
    container.down = True
    r = await client.get("/", headers=at_own(cookie))
    assert r.status_code == 502 and "antwoordt niet" in r.text


async def test_uitloggen_of_geen_beheerder_meer_sluit_de_deur(
    client, admin, settings, rt, container, monkeypatch
):
    headers, tokens = admin
    await configure(client, headers)
    cookie = await enter(client, headers)
    assert (await client.get("/", headers=at_own(cookie))).status_code == 200
    # Geen beheerder meer: na de cache van 15 s niet meer
    async with maker(settings)() as session:
        await session.execute(update(User).values(role="user"))
        await session.commit()
    assert (await client.get("/", headers=at_own(cookie))).status_code == 200  # nog in de cache
    now = gate.clock()
    monkeypatch.setattr(gate, "clock", lambda: now + gate.CACHE_SECONDS + 1)
    assert (await client.get("/", headers=at_own(cookie))).status_code == 401
    async with maker(settings)() as session:
        await session.execute(update(User).values(role="admin"))
        await session.commit()
    assert (await client.get("/", headers=at_own(cookie))).status_code == 200
    # Uitloggen: meteen, zonder op de cache te wachten
    r = await client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 204
    assert (await client.get("/", headers=at_own(cookie))).status_code == 401


async def test_de_stand(client, admin, rt, container):
    headers, _ = admin
    await configure(client, headers)
    assert (await client.get(API, headers=headers)).json() == {"address": ADDRESS, "state": "ok"}
    assert container.requests[-1].url == httpx.URL(f"{CONTAINER}/api/health")
    assert container.requests[-1].headers["authorization"] == BASIC
    count = len(container.requests)
    await client.get(API, headers=headers)
    assert len(container.requests) == count  # 30 s onthouden
    host.clear()
    container.answer = (401, [], b"")
    assert (await client.get(API, headers=headers)).json()["state"] == "auth"
    host.clear()
    container.down = True
    assert (await client.get(API, headers=headers)).json()["state"] == "down"
