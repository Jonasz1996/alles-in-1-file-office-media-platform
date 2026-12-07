"""Netwerk testen (plugins netwerk-snelheid en netwerk-sitecheck; routers/netwerk_*.py,
app/netwerk/sitecheck.py, docs/netwerk.md). Geen echte websites: de onderdelen van de site-check
zijn los getest, de route met een nagebootst verslag."""

from __future__ import annotations

import httpx
import pytest

from app.main import app
from app.netwerk import sitecheck as S
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
SP = "/api/v1/netwerk/snelheid"
SC = "/api/v1/netwerk/sitecheck"


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


def test_manifest():
    by = catalog.by_id()
    assert by["netwerk-snelheid"].default_on and by["netwerk-sitecheck"].default_on
    assert not by["netwerk-snelheid"].requires


async def test_snelheid(client, admin, rt):
    headers, _ = admin
    assert (await client.get(f"{SP}/ping", headers=headers)).status_code == 204
    r = await client.get(f"{SP}/download?mb=0.5", headers=headers)
    assert r.status_code == 200 and len(r.content) == 512 * 1024
    assert r.headers["cache-control"].startswith("no-store")
    assert r.headers["content-type"] == "application/octet-stream"
    r = await client.post(f"{SP}/upload", content=b"x" * 300_000, headers=headers)
    assert r.json()["bytes"] == 300_000
    r = await client.post(
        f"{SP}/resultaten",
        json={"download": 940.5, "upload": 600, "ping": 2.1, "jitter": 0.4, "label": "Laptop"},
        headers=headers,
    )
    assert r.status_code == 201 and r.json()["target"] == "Laptop"
    items = (await client.get(f"{SP}/resultaten", headers=headers)).json()["items"]
    assert items[0]["download"] == 940.5
    assert (
        await client.delete(f"{SP}/resultaten/{items[0]['id']}", headers=headers)
    ).status_code == 204
    assert (await client.get(f"{SP}/ping")).status_code == 401


def test_onderdelen():
    assert S.normalize("voorbeeld.be") == "https://voorbeeld.be"
    with pytest.raises(S.CheckError):
        S.normalize("https://a:b@x.be")
    assert S.registrable("www.shop.voorbeeld.be") == "voorbeeld.be"
    assert S.registrable("www.bbc.co.uk") == "bbc.co.uk"
    with pytest.raises(S.CheckError):
        S.allowed(["192.168.1.5"], allow_lan=False)
    S.allowed(["192.168.1.5"], allow_lan=True)
    with pytest.raises(S.CheckError):
        S.allowed(["127.0.0.1"], allow_lan=True)
    h = S.check_headers(
        {"strict-transport-security": "max-age=1", "x-frame-options": "DENY"}, https=True
    )
    assert h["present"]["x-frame-options"] == "DENY" and 0 < h["score"] < 50
    assert S.check_headers({"strict-transport-security": "x"}, https=False)["score"] == 0
    c = S.cookie_info("sid=1; Path=/; Secure; HttpOnly; SameSite=Lax")
    assert c == {
        "name": "sid",
        "secure": True,
        "httponly": True,
        "samesite": "Lax",
        "expires": None,
    }
    html = """<html lang="nl"><head><title> Mijn  site </title>
    <meta name="description" content="Over ons"><meta name="generator" content="WordPress 6.8">
    <meta property="og:title" content="OG"><link rel="canonical" href="https://x.be/">
    <script src="/wp-includes/js/jquery/jquery.min.js"></script></head>
    <body><a href="/">a</a></body></html>"""
    p = S.check_page(html, {"server": "nginx", "cf-ray": "abc"})
    assert p["title"] == "Mijn site" and p["lang"] == "nl" and p["og"]["title"] == "OG"
    assert p["tech"][0] == "WordPress 6.8"
    assert {"WordPress", "jQuery", "nginx", "Cloudflare"} <= set(p["tech"])
    report = {
        "tls": {"ok": True, "data": {"valid": True, "days_left": 5, "version": "TLSv1.3"}},
        "redirect_https": {"ok": True, "data": False},
        "headers": {"ok": True, "data": {"score": 30}},
        "dns": {
            "ok": True,
            "data": {"dnssec": True, "mail": {"mx": True, "spf": "v=spf1", "dmarc": None}},
        },
        "http": {"ok": True, "data": {"cookies": [{"secure": False, "httponly": True}]}},
        "ports": {"ok": True, "data": [{"port": 3306, "open": True}]},
    }
    s = S.score(report)
    assert set(s["notes"]) == {
        "tls_expiring",
        "no_https_redirect",
        "headers",
        "dmarc",
        "cookies",
        "ports",
    }
    assert s["value"] == 100 - 10 - 10 - 21 - 5 - 5 - 10


async def test_http_keten():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oud":
            return httpx.Response(301, headers={"location": "/nieuw"})
        return httpx.Response(
            200,
            text="<title>Nieuw</title>",
            headers={"set-cookie": "a=1; Secure", "content-type": "text/html"},
        )

    out = await S.check_http("https://x.test/oud", False, transport=httpx.MockTransport(handler))
    assert [c["status"] for c in out["chain"]] == [301, 200]
    assert out["final_url"] == "https://x.test/nieuw" and out["cookies"][0]["secure"]
    assert out["_body"] == "<title>Nieuw</title>"


async def test_sitecheck_route(client, admin, rt, monkeypatch):
    headers, _ = admin
    seen = {}

    async def fake_run(url, **kw):
        seen.update(kw, url=url)
        return {"url": "https://x.be", "host": "x.be", "score": {"value": 80, "notes": []}}

    monkeypatch.setattr(S, "run", fake_run)
    r = await client.post(SC, json={"url": "x.be"}, headers=headers)
    assert r.status_code == 200 and r.json()["score"]["value"] == 80
    assert seen["allow_lan"] is True and seen["doh_url"] == S.DEFAULT_DOH and seen["ports"]
    items = (await client.get(SC, headers=headers)).json()["items"]
    assert items[0]["target"] == "x.be" and items[0]["score"] == 80
    one = (await client.get(f"{SC}/{items[0]['id']}", headers=headers)).json()
    assert one["host"] == "x.be"

    async def bad(url, **kw):
        raise S.CheckError("Dat adres kan niet")

    monkeypatch.setattr(S, "run", bad)
    r = await client.post(SC, json={"url": "localhost"}, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "sitecheck_invalid"
    assert (await client.delete(f"{SC}/{items[0]['id']}", headers=headers)).status_code == 204


async def test_uit_is_weg(client, admin, rt):
    headers, _ = admin
    await client.post("/api/v1/admin/plugins/netwerk-snelheid/disable", headers=headers)
    assert (await client.get(f"{SP}/ping", headers=headers)).status_code == 404
    assert (await client.get(SC, headers=headers)).status_code == 200
