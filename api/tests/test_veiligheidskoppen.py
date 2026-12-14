"""Veiligheidskoppen op elke soort antwoord (BACKLOG punt 31).

Eén plek die nagaat dat de pagina, de API (ook een fout), een download, een openbare link,
WebDAV en CalDAV dezelfde koppen krijgen: nosniff, geen frames van elders, referrer same-origin
en de permissions-policy. De pagina heeft daarbij de CSP van de web-app (met frame-ancestors
'none'), geüploade HTML en SVG komen in een sandbox, en HSTS staat er alleen over https met een
actief certificaat. Een nieuwe route die buiten de Edge om antwoordt, valt hier op.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from app.certs import HttpsConfig
from app.main import WEB_CSP, app
from tests.test_certs import DOMAIN, write_cert
from tests.test_nextcloud import app_password
from tests.test_public import bearer, new_link, open_link

pytestmark = pytest.mark.anyio

ME = "jonas@example.nl"
DAV = f"/remote.php/dav/files/{ME}/"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
HTML = b"<!doctype html><html><body><script>alert(1)</script></body></html>"


def basis(r, what: str) -> None:
    """De koppen die op elk antwoord horen, wat het ook is."""
    h = r.headers
    assert h.get("x-content-type-options") == "nosniff", what
    assert h.get("x-frame-options") == "DENY", what
    assert h.get("referrer-policy") == "same-origin", what
    assert (
        h.get("permissions-policy")
        == "camera=(self), microphone=(self), display-capture=(self), geolocation=()"
    ), what
    # Over http geen HSTS: die hoort alleen bij https met een actief certificaat
    assert "strict-transport-security" not in h, what


def pagina(r, what: str) -> None:
    basis(r, what)
    csp = r.headers.get("content-security-policy")
    assert csp == WEB_CSP, what
    assert "frame-ancestors 'none'" in csp and "unsafe-inline" not in csp, what


def sandbox(r, what: str) -> None:
    basis(r, what)
    assert r.headers.get("content-security-policy") == "sandbox", what


@pytest.fixture
def web(settings):
    root = settings.web_dist
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<html>app</html>")
    (root / "assets" / "app-1.js").write_text("console.log(1)")
    return root


async def test_elke_soort_antwoord(client, admin, web):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    dav = await app_password(client, headers)

    # De web-app: pagina's, de SPA-terugval (ook voor /s/<token>) en de bestanden
    for path in ("/", "/map/x", "/beheer/beveiliging", "/s/iets", "/assets/app-1.js"):
        r = await client.get(path)
        assert r.status_code == 200, path
        pagina(r, path)
    r = await client.get("/assets/weg.js")
    assert r.status_code == 404
    basis(r, "/assets/weg.js")

    # De API: gewoon, een fout, zonder aanmelding en een te groot verzoek
    for path, hdrs, status in (
        ("/health", {}, 200),
        ("/api/v1/auth/me", headers, 200),
        ("/api/v1/auth/me", {}, 401),
        ("/api/v1/bestaat-niet", headers, 404),
        ("/api/v1/agenda/tasks", headers, 200),
    ):
        r = await client.get(path, headers=hdrs)
        assert r.status_code == status, (path, r.text)
        basis(r, path)
        assert "content-security-policy" not in r.headers, path

    # WebDAV: zetten, lijst, ophalen (HTML en SVG in een sandbox), en zonder aanmelding
    for name, data in (("kwaad.svg", SVG), ("kwaad.html", HTML), ("goed.txt", b"hallo")):
        r = await client.put(DAV + name, content=data, headers=dav)
        assert r.status_code == 201, r.text
        basis(r, f"PUT {name}")
    r = await client.request("PROPFIND", DAV, headers={**dav, "Depth": "1"})
    assert r.status_code == 207
    basis(r, "PROPFIND")
    for name in ("kwaad.svg", "kwaad.html"):
        r = await client.get(DAV + name, headers=dav)
        assert r.status_code == 200
        sandbox(r, f"WebDAV {name}")
    r = await client.get(DAV + "goed.txt", headers=dav)
    basis(r, "WebDAV goed.txt")
    assert "content-security-policy" not in r.headers
    r = await client.request("PROPFIND", DAV)
    assert r.status_code == 401
    basis(r, "PROPFIND zonder aanmelding")

    # CalDAV: ontdekken en de agenda's
    r = await client.request("PROPFIND", "/.well-known/caldav")
    assert r.status_code == 301
    basis(r, "/.well-known/caldav")
    r = await client.request(
        "PROPFIND", f"/remote.php/dav/calendars/{ME}/", headers={**dav, "Depth": "1"}
    )
    assert r.status_code == 207
    basis(r, "CalDAV")

    # De bestanden via de API: ophalen en de downloadlink
    children = (
        await client.get(f"/api/v1/files/{me['root_id']}/children", headers=headers)
    ).json()["children"]
    ids = {c["name"]: c["id"] for c in children}
    for name in ("kwaad.svg", "kwaad.html"):
        node = ids[name]
        r = await client.get(f"/api/v1/files/{node}/content", headers=headers)
        assert r.status_code == 200
        sandbox(r, f"content {name}")
        r = await client.get(f"/api/v1/files/{node}/content?inline=true", headers=headers)
        sandbox(r, f"content inline {name}")
        link = (await client.post(f"/api/v1/files/{node}/download-link", headers=headers)).json()
        r = await client.get(link["url"])
        assert r.status_code == 200, r.text
        sandbox(r, f"downloadlink {name}")

    # Een openbare link op de map: openen, de lijst en de download
    folder = (
        await client.post(
            f"/api/v1/files/{me['root_id']}/folders", json={"name": "Gedeeld"}, headers=headers
        )
    ).json()["id"]
    r = await client.put(f"{DAV}Gedeeld/kwaad.svg", content=SVG, headers=dav)
    assert r.status_code == 201
    shared = await new_link(client, headers, folder, permission="read")
    opened = await open_link(client, shared)
    key = bearer(opened["key"])
    r = await client.get("/api/v1/public/children", headers=key)
    assert r.status_code == 200
    basis(r, "public children")
    [item] = r.json()["children"]
    r = await client.get(f"/api/v1/public/download/{item['id']}", headers=key)
    assert r.status_code == 200
    sandbox(r, "public download")
    r = await client.post("/api/v1/public/open", json={"token": "onzin"})
    assert r.status_code == 404
    basis(r, "public open fout")


async def test_hsts_alleen_over_https_met_certificaat(client, certs, settings, web):
    """Over https met een actief certificaat en PLATFORM_HSTS staat HSTS op elk soort antwoord;
    via het IP-adres in je LAN (http) nooit, ook niet als er een certificaat is. Zonder
    PLATFORM_HSTS nooit (webcheck 14/12 ronde 2: dat doet de reverse proxy)."""
    certs.config = HttpsConfig(domain=DOMAIN)
    write_cert(certs, DOMAIN)
    certs.load_files()
    certs.serving = True
    async with AsyncClient(transport=ASGITransport(app=app), base_url=f"https://{DOMAIN}") as c:
        assert "strict-transport-security" not in (await c.get("/health")).headers
    certs.settings.hsts = True

    r = await client.get("/health", headers={"Host": "192.168.1.20"})
    assert r.status_code == 200 and "strict-transport-security" not in r.headers

    async with AsyncClient(transport=ASGITransport(app=app), base_url=f"https://{DOMAIN}") as c:
        for path, status in (
            ("/", 200),
            ("/assets/app-1.js", 200),
            ("/health", 200),
            ("/api/v1/auth/me", 401),
            ("/api/v1/bestaat-niet", 404),
            ("/remote.php/dav/", 401),
        ):
            r = await c.request("PROPFIND" if "dav" in path else "GET", path)
            assert r.status_code == status, (path, r.text)
            assert (
                r.headers.get("strict-transport-security") == "max-age=31536000; includeSubDomains"
            ), path
            assert r.headers.get("x-content-type-options") == "nosniff", path
