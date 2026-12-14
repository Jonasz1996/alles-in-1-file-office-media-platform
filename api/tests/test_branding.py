"""Huisstijl (app/routers/branding.py): een eigen logo en achtergrond, zoals bij Nextcloud."""

from __future__ import annotations

import pytest

from app.routers import branding
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 64
WEBP = b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 64


@pytest.fixture(autouse=True)
def _lege_cache():
    branding._cache.clear()
    yield
    branding._cache.clear()


async def test_logo_en_achtergrond(client, admin):
    headers, _ = admin
    assert (await client.get("/api/v1/branding")).json() == {
        "logo": None,
        "background": None,
        "accent": None,
        "locale": None,
        "locale_set": False,
    }
    assert (await client.get("/api/v1/branding/logo")).status_code == 404

    r = await client.put("/api/v1/admin/branding/logo", headers=headers, content=PNG)
    assert r.status_code == 200, r.text
    v = r.json()["logo"]
    assert v and r.json()["background"] is None
    r = await client.put("/api/v1/admin/branding/background", headers=headers, content=WEBP)
    assert r.json() == {
        "logo": v,
        "background": r.json()["background"],
        "accent": None,
        "locale": None,
        "locale_set": False,
    }

    # Openbaar (het inlogscherm), met de juiste v voor altijd in de cache
    assert (await client.get("/api/v1/branding")).json()["logo"] == v
    r = await client.get(f"/api/v1/branding/logo?v={v}")
    assert r.status_code == 200 and r.content == PNG
    assert r.headers["content-type"] == "image/png" and "immutable" in r.headers["cache-control"]
    r = await client.get("/api/v1/branding/background")
    assert r.headers["content-type"] == "image/webp" and r.headers["cache-control"] == "no-cache"
    r = await client.get("/api/v1/branding/logo", headers={"if-none-match": f'"{v}"'})
    assert r.status_code == 304

    r = await client.delete("/api/v1/admin/branding/logo", headers=headers)
    assert r.json()["logo"] is None and r.json()["background"]
    assert (await client.get("/api/v1/branding/logo")).status_code == 404


async def test_alleen_afbeeldingen_niet_te_groot_en_alleen_beheerders(client, admin, settings):
    headers, _ = admin
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    r = await client.put("/api/v1/admin/branding/logo", headers=headers, content=svg)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "invalid_input"
    big = PNG + b"\0" * (1024 * 1024)
    r = await client.put("/api/v1/admin/branding/logo", headers=headers, content=big)
    assert r.status_code == 413 and r.json()["detail"]["code"] == "too_large"
    # De achtergrond mag groter
    r = await client.put("/api/v1/admin/branding/background", headers=headers, content=big)
    assert r.status_code == 200
    assert (
        await client.put("/api/v1/admin/branding/favicon", headers=headers, content=PNG)
    ).status_code == 422

    async with maker(settings)() as s:
        await create_user(s, "eva@example.com")
        await s.commit()
    r = await client.post(
        "/api/v1/auth/login", json={"email": "eva@example.com", "password": PASSWORD}
    )
    eva = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.put("/api/v1/admin/branding/logo", headers=eva, content=PNG)
    assert r.status_code == 403
    assert (
        await client.delete("/api/v1/admin/branding/background", headers=eva)
    ).status_code == 403
    assert (await client.put("/api/v1/admin/branding/logo", content=PNG)).status_code == 401


async def test_accentkleur(client, admin):
    headers, _ = admin
    r = await client.put("/api/v1/admin/branding", headers=headers, json={"accent": "#E0457B"})
    assert r.status_code == 200 and r.json()["accent"] == "#e0457b"
    assert (await client.get("/api/v1/branding")).json()["accent"] == "#e0457b"
    for bad in ("red", "#fff", "#12345g", "url(x)"):
        r = await client.put("/api/v1/admin/branding", headers=headers, json={"accent": bad})
        assert r.status_code == 422, bad
    r = await client.put("/api/v1/admin/branding", headers=headers, json={"accent": None})
    assert r.json()["accent"] is None
    assert (
        await client.put("/api/v1/admin/branding", json={"accent": "#000000"})
    ).status_code == 401


async def test_standaardtaal_van_de_installatie(client, admin, monkeypatch):
    headers, _ = admin
    r = await client.get("/api/v1/branding")
    assert r.json()["locale"] is None and r.json()["locale_set"] is False
    # Met PLATFORM_DEFAULT_LOCALE, zonder keuze in Beheer
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "default_locale", "en")
    assert (await client.get("/api/v1/branding")).json()["locale"] == "en"
    # Een keuze in Beheer wint, en raakt de accentkleur niet
    await client.put("/api/v1/admin/branding", json={"accent": "#112233"}, headers=headers)
    r = await client.put("/api/v1/admin/branding", json={"locale": "nl"}, headers=headers)
    assert r.json()["locale"] == "nl" and r.json()["locale_set"] is True
    assert r.json()["accent"] == "#112233"
    r = await client.put("/api/v1/admin/branding", json={"locale": "fr"}, headers=headers)
    assert r.status_code == 422
    r = await client.put("/api/v1/admin/branding", json={"locale": None}, headers=headers)
    assert r.json()["locale"] == "en" and r.json()["locale_set"] is False
    assert r.json()["accent"] == "#112233"
