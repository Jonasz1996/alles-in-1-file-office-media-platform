"""Statusadres in het LAN (plugin statusadres, Jonas 8-12, docs/statusadres.md): de tellers van
OpenSubtitles zonder login, alleen vanuit het eigen netwerk, gecachet, en nooit de sleutel of het
account in het antwoord. Tegen een nep-API."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from starlette.requests import Request

from app import plugins
from app.arr import opensubs
from app.arr import settings as arr_settings
from app.main import app
from app.plugins import catalog, runtime
from app.routers import statusadres
from tests.factories import code_of, maker

pytestmark = pytest.mark.anyio

URL = "/api/v1/status/opensubtitles"
PUBLIC = "81.82.83.84"


class FakeOS:
    def __init__(self) -> None:
        self.logins = 0
        self.infos = 0
        self.tokens: list[str] = []
        self.fail_login: int | None = None
        self.fail_info: int | None = None
        self.reject_token = ""  # dit token geldt niet meer (401 op /infos/user)
        self.user = {
            "allowed_downloads": 20,
            "remaining_downloads": 15,
            "downloads_count": 5,
            "level": "Sub leecher",
            "user_id": 4242,
            "ext_installed": False,
            "vip": False,
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["User-Agent"].startswith("AllesInEen")
        assert request.headers["Api-Key"] == "sleutel"
        path = request.url.path
        if path.endswith("/login"):
            self.logins += 1
            if self.fail_login:
                return httpx.Response(self.fail_login, text="{}")
            body = json.loads(request.content)
            assert body == {"username": "jonas", "password": "geheim"}
            token = f"tok{self.logins}"
            return httpx.Response(
                200,
                text=json.dumps(
                    {
                        "token": token,
                        "base_url": "vip-api.opensubtitles.com",
                        "user": {"allowed_downloads": 20},
                    }
                ),
            )
        if path.endswith("/infos/user"):
            assert request.method == "GET"
            assert request.url.host == "vip-api.opensubtitles.com"  # de base_url van /login
            self.infos += 1
            token = request.headers["Authorization"].removeprefix("Bearer ")
            self.tokens.append(token)
            if self.fail_info:
                return httpx.Response(self.fail_info, text="{}")
            if token == self.reject_token:
                return httpx.Response(401, text="{}")
            return httpx.Response(200, text=json.dumps({"data": self.user}))
        return httpx.Response(404)


@pytest.fixture
async def rt(settings):
    plugins.reset_cache()
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins
    plugins.reset_cache()


@pytest.fixture
def fake(monkeypatch):
    fake = FakeOS()
    monkeypatch.setattr(
        arr_settings,
        "http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake)),
    )
    monkeypatch.setattr(statusadres, "CACHE", statusadres._Cache())
    return fake


async def configure(settings, key="sleutel", username="jonas", password="geheim"):
    async with maker(settings)() as session:
        conf = arr_settings.OpenSubsConf(key, username, password, ("nl", "en"))
        await arr_settings.store_opensubs(session, settings, conf)


def expire():
    """De cache is verlopen (zonder 15 minuten te wachten)."""
    statusadres.CACHE.at -= statusadres.CACHE_S + 1


def test_manifest():
    p = catalog.by_id()["statusadres"]
    assert p.builtin and p.default_on and not p.off_by_default
    assert p.routers == ("app.routers.statusadres:router",)
    assert not p.migrations and not p.tasks and not p.hooks and not p.options
    assert p.permissions == ("netwerk",) and p.menu == "media"


def _request(host: str | None, headers: list[tuple[str, str]] = ()) -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": URL,
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers],
        "client": (host, 5000) if host else None,
    }
    return Request(scope)


def test_alleen_het_lan():
    for host in ("192.168.10.20", "10.1.2.3", "172.16.0.9", "172.31.255.1", "127.0.0.1", "::1"):
        assert statusadres.from_lan(_request(host)), host
    for host in ("fd00::5", "fe80::1", "::ffff:192.168.1.5", "169.254.3.4"):
        assert statusadres.from_lan(_request(host)), host
    for host in (PUBLIC, "172.32.0.1", "100.64.0.1", "2a02:1810::1", "::ffff:8.8.8.8", None):
        assert not statusadres.from_lan(_request(host)), host
    # Via een proxy (Nginx Proxy Manager): elk adres onderweg telt
    lan = "192.168.10.30"
    for headers in (
        [("X-Forwarded-For", PUBLIC)],
        [("X-Forwarded-For", f"192.168.1.5, {PUBLIC}")],
        [("X-Forwarded-For", "192.168.1.5"), ("X-Forwarded-For", PUBLIC)],
        [("X-Real-IP", PUBLIC)],
        [("Forwarded", f"for={PUBLIC};proto=https")],
        [("Forwarded", 'for="[2a02:1810::1]:4711"')],
        [("Forwarded", "for=192.168.1.5, for=unknown")],
        [("X-Forwarded-For", "onbekend")],
    ):
        assert not statusadres.from_lan(_request(lan, headers)), headers
    for headers in (
        [("X-Forwarded-For", "192.168.1.5, 10.0.0.2")],
        [("X-Real-IP", "192.168.1.5")],
        [("Forwarded", 'for=192.168.1.5:4711;proto=http, for="[fd00::7]"')],
    ):
        assert statusadres.from_lan(_request(lan, headers)), headers


def test_tellers_van_infos_user():
    row = {"allowed_downloads": 20, "remaining_downloads": 15, "downloads_count": 5}
    assert opensubs.parse_user_info({"data": row}) == opensubs.UserInfo(20, 15, 5)
    assert opensubs.parse_user_info({"data": {"attributes": row}}) == opensubs.UserInfo(20, 15, 5)
    # Zonder remaining: wat er van de grens over is
    assert opensubs.parse_user_info(
        {"data": {"allowed_downloads": 20, "downloads_count": 25}}
    ) == opensubs.UserInfo(20, 0, 25)
    for bad in (None, [], {"data": None}, {"data": {"level": "Sub leecher"}}, {"data": []}):
        with pytest.raises(opensubs.OpenSubsError):
            opensubs.parse_user_info(bad)


def test_volgende_middernacht_utc():
    brussel = timezone(timedelta(hours=1))
    for moment, reset in (
        (datetime(2026, 12, 8, 13, 0, tzinfo=UTC), datetime(2026, 12, 9, tzinfo=UTC)),
        (datetime(2026, 12, 8, 23, 59, 59, tzinfo=UTC), datetime(2026, 12, 9, tzinfo=UTC)),
        (datetime(2026, 12, 9, 0, 0, tzinfo=UTC), datetime(2026, 12, 10, tzinfo=UTC)),
        (datetime(2026, 12, 9, 0, 30, tzinfo=brussel), datetime(2026, 12, 9, tzinfo=UTC)),
        (datetime(2026, 12, 31, 18, 0, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)),
    ):
        assert statusadres.reset_after(moment) == reset, moment


async def test_zonder_sleutel_en_zonder_account(client, settings, rt, fake):
    r = await client.get(URL)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "opensubtitles": {
            "status": "not_configured",
            "remaining_downloads": None,
            "allowed_downloads": None,
            "downloads_count": None,
            "reset_time_utc": None,
            "checked_at": None,
        }
    }
    await configure(settings, username=None, password=None)
    r = await client.get(URL)
    assert r.json()["opensubtitles"]["status"] == "no_account"
    assert fake.logins == fake.infos == 0


async def test_tellers_gecachet_en_zonder_account_in_het_antwoord(client, settings, rt, fake):
    await configure(settings)
    before = datetime.now(UTC).replace(microsecond=0)
    r = await client.get(URL)  # zonder login of sleutel
    assert r.status_code == 200, r.text
    assert r.headers["Cache-Control"] == "no-store"
    os_ = r.json()["opensubtitles"]
    assert os_["status"] == "ok"
    assert (os_["remaining_downloads"], os_["allowed_downloads"], os_["downloads_count"]) == (
        15,
        20,
        5,
    )
    checked = datetime.fromisoformat(os_["checked_at"].replace("Z", "+00:00"))
    assert before <= checked <= datetime.now(UTC)
    assert os_["reset_time_utc"] == statusadres.reset_after(checked).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert os_["reset_time_utc"].endswith("T00:00:00Z")
    # Nooit de sleutel, het account, het wachtwoord, het user_id of het niveau
    for secret in ("sleutel", "jonas", "geheim", "4242", "leecher", "tok1", "vip"):
        assert secret not in r.text.lower(), secret
    assert (fake.logins, fake.infos) == (1, 1)

    # Gecachet: vaak vragen = één vraag aan OpenSubtitles
    for _ in range(5):
        assert (await client.get(URL)).json() == r.json()
    assert (fake.logins, fake.infos) == (1, 1)

    # Na de cache: opnieuw vragen, met hetzelfde token (geen nieuwe login)
    fake.user["remaining_downloads"], fake.user["downloads_count"] = 14, 6
    expire()
    os_ = (await client.get(URL)).json()["opensubtitles"]
    assert (os_["status"], os_["remaining_downloads"]) == ("ok", 14)
    assert (fake.logins, fake.infos) == (1, 2) and fake.tokens == ["tok1", "tok1"]

    # Het token geldt niet meer: één keer opnieuw inloggen
    fake.reject_token = "tok1"
    expire()
    os_ = (await client.get(URL)).json()["opensubtitles"]
    assert (os_["status"], os_["remaining_downloads"]) == ("ok", 14)
    assert (fake.logins, fake.tokens) == (2, ["tok1", "tok1", "tok1", "tok2"])


async def test_fout_geeft_de_laatste_goede_tellers(client, settings, rt, fake):
    await configure(settings)
    good = (await client.get(URL)).json()["opensubtitles"]
    fake.fail_info = 503
    expire()
    os_ = (await client.get(URL)).json()["opensubtitles"]
    assert os_ == {**good, "status": "stale", "error": "failed"}
    # Ook de fout zelf blijft even in de cache
    await client.get(URL)
    assert fake.infos == 2


async def test_geweigerd_account_en_andere_sleutel(client, settings, rt, fake):
    await configure(settings, password="fout")
    fake.fail_login = 401
    r = await client.get(URL)
    assert r.status_code == 200
    assert r.json()["opensubtitles"] == {
        "status": "error",
        "remaining_downloads": None,
        "allowed_downloads": None,
        "downloads_count": None,
        "reset_time_utc": None,
        "checked_at": None,
        "error": "refused",
    }
    assert "fout" not in r.text
    # Een ander account in Beheer: meteen opnieuw, ook binnen de cache
    fake.fail_login = None
    await configure(settings)
    os_ = (await client.get(URL)).json()["opensubtitles"]
    assert (os_["status"], os_["remaining_downloads"]) == ("ok", 15)
    assert fake.logins == 2


async def test_van_buiten_het_lan_geweigerd(client, settings, rt, fake):
    # client zet de instellingen van de test (dependency_overrides); hieronder eigen vragers
    # met een ander adres
    await configure(settings)
    async with AsyncClient(
        transport=ASGITransport(app=app, client=(PUBLIC, 5000)), base_url="http://test"
    ) as outside:
        r = await outside.get(URL)
    assert r.status_code == 403
    assert code_of(r) == "lan_only"
    async with AsyncClient(
        transport=ASGITransport(app=app, client=("192.168.10.2", 5000)), base_url="http://test"
    ) as npm:
        # Nginx Proxy Manager zonder PLATFORM_TRUSTED_PROXIES: NPM lijkt de vrager
        r = await npm.get(URL, headers={"X-Forwarded-For": PUBLIC, "X-Real-IP": PUBLIC})
        assert r.status_code == 403
        r = await npm.get(URL, headers={"X-Forwarded-For": "192.168.10.50"})
        assert r.status_code == 200
    assert fake.infos == 1  # de geweigerde vragen kostten niets


async def test_plugin_uit_is_geen_adres(client, settings, rt, fake):
    async with maker(settings)() as session:
        await plugins.store(session, "statusadres", enabled=False)
    await rt.refresh()
    assert (await client.get(URL)).status_code == 404
