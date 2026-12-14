"""Ingebedde pagina's (plugins home-assistant en homepage, docs/inbedden.md; bugfixronde 8/12
punt 18): standaard uit, het adres uit de opties, alleen de origin daarvan in frame-src van de
CSP zolang de plugin aan staat, en niet voor gasten. Geen login of SSO in het platform."""

from __future__ import annotations

import pytest

from app import plugins
from app.main import WEB_CSP, app, web_csp
from app.plugins import catalog, runtime
from tests.factories import code_of, maker
from tests.test_shares import person

pytestmark = pytest.mark.anyio

HA = "https://homeassistant.example.org"


def test_manifest():
    for plugin_id, menu in (("home-assistant", "thuis"), ("homepage", "start")):
        p = catalog.by_id()[plugin_id]
        assert p.builtin and not p.default_on and p.off_by_default
        assert not p.migrations and not p.tasks and not p.hooks and not p.permissions
        assert p.frame_option == "url" and p.menu == menu
        assert [o.key for o in p.options] == ["url"] and p.options[0].kind == "url"
    # Niemand anders bedt iets in, behalve Moonlight Web in Gaming (tests/test_gaming.py)
    assert [p.id for p in catalog.PLUGINS if p.frame_option] == [
        "gaming",
        "home-assistant",
        "homepage",
    ]


def test_origin_van_een_adres():
    assert plugins.origin_of(f"{HA}/lovelace/0?kiosk") == HA
    assert plugins.origin_of("  HTTPS://HomeAssistant.Example.org:8123/  ") == (
        "https://homeassistant.example.org:8123"
    )
    assert plugins.origin_of("http://192.168.10.5:8123") == "http://192.168.10.5:8123"
    assert plugins.origin_of("https://[fd00::5]:8123/") == "https://[fd00::5]:8123"
    for bad in (
        "",
        None,
        42,
        "javascript:alert(1)",
        "ftp://ha.example.org",
        "http://",
        "ha.example.org",
        "https://jonas:geheim@ha.example.org",
        "https://ha.example.org:99999",
        # Tekens die de CSP-header zouden openbreken
        "https://ha.example.org;script-src *",
        "https://ha.example.org'unsafe-inline'",
        "https://ha example.org",
        "https://ha.example.org\r\nX-Evil: 1",
    ):
        assert plugins.origin_of(bad) == "", bad


def test_adres_in_de_stand():
    def state(url, enabled=True):
        return plugins.effective({"home-assistant": {"enabled": enabled, "options": {"url": url}}})

    assert plugins.frame_url(state(f"{HA}/dashboard-thuis"), "home-assistant") == (
        f"{HA}/dashboard-thuis"
    )
    assert plugins.frame_url(state("javascript:alert(1)"), "home-assistant") == ""
    assert plugins.frame_url(state(""), "home-assistant") == ""
    assert plugins.frame_url(state(HA), "homepage") == ""  # niet ingevuld
    assert plugins.frame_url(state(HA), "gaming") == ""  # niet ingevuld
    assert plugins.frame_url(state(HA), "dashboard") == ""  # geen frame_option


async def test_csp_volgt_de_plugins(settings, client):
    root = settings.web_dist
    root.mkdir(parents=True)
    (root / "index.html").write_text("<html>app</html>")
    (root / "sw.js").write_text("(function(){})();")

    # Standaard: precies WEB_CSP (gelijk aan web/nginx.conf), ook voor de ETag
    r = await client.get("/")
    assert r.headers["content-security-policy"] == WEB_CSP == web_csp()
    plain = r.headers["etag"]

    async with maker(settings)() as session:
        await plugins.store(session, "home-assistant", enabled=True, options={"url": f"{HA}/x"})
        # Aan maar zonder geldig adres: niets erbij
        await plugins.store(
            session, "homepage", enabled=True, options={"url": "https://a.example;script-src *"}
        )
    r = await client.get("/home-assistant")
    csp = r.headers["content-security-policy"]
    assert f"frame-src 'self' https://www.youtube-nocookie.com {HA};" in csp
    assert csp.replace(f" {HA}", "") == WEB_CSP
    assert "script-src" not in csp
    # Een andere CSP is een ander antwoord: de oude ETag geeft geen 304
    assert r.headers["etag"] != plain
    r = await client.get("/", headers={"If-None-Match": plain})
    assert r.status_code == 200
    r2 = await client.get("/", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304
    # Andere bestanden dan html houden hun ETag
    assert "content-security-policy" in (await client.get("/sw.js")).headers

    async with maker(settings)() as session:
        await plugins.store(session, "homepage", options={"url": "https://home.example.org/"})
    assert web_csp().endswith(
        f"frame-src 'self' https://www.youtube-nocookie.com {HA} https://home.example.org; "
        "manifest-src 'self'; worker-src 'self'"
    )

    async with maker(settings)() as session:
        await plugins.store(session, "home-assistant", enabled=False)
        await plugins.store(session, "homepage", enabled=False)
    assert web_csp() == WEB_CSP
    assert (await client.get("/")).headers["etag"] == plain


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def test_adres_ophalen(settings, client, admin, rt):
    headers, _ = admin
    for path in ("/api/v1/home-assistant", "/api/v1/homepage"):
        assert (await client.get(path, headers=headers)).status_code == 404  # standaard uit

    async with maker(settings)() as session:
        await plugins.store(session, "home-assistant", enabled=True)
        await plugins.store(session, "homepage", enabled=True, options={"url": "http://home:3000"})
    await rt.refresh()

    # Nog geen adres: leeg (de pagina wijst de beheerder naar Beheer → Plugins)
    r = await client.get("/api/v1/home-assistant", headers=headers)
    assert r.status_code == 200 and r.json() == {"url": ""}
    r = await client.get("/api/v1/homepage", headers=headers)
    assert r.json() == {"url": "http://home:3000"}

    async with maker(settings)() as session:
        await plugins.store(session, "home-assistant", options={"url": f"{HA}/lovelace/thuis"})
    user, _ = await person(client, headers, "bas@example.nl")
    r = await client.get("/api/v1/home-assistant", headers=user)
    assert r.json() == {"url": f"{HA}/lovelace/thuis"}

    guest, _ = await person(client, headers, "gijs@example.nl", role="guest")
    r = await client.get("/api/v1/home-assistant", headers=guest)
    assert r.status_code == 403 and code_of(r) == "guest"
    assert (await client.get("/api/v1/home-assistant")).status_code == 401
