"""De eenmalige setup-code voor de eerste beheerder (installatietest 14/12, app/setupcode.py)."""

import pytest

from app import setupcode
from app.config import get_settings
from app.main import app
from tests.conftest import ADMIN

pytestmark = pytest.mark.anyio


@pytest.fixture
def met_code(settings):
    """De settings van de test, maar met de setup-code aan (conftest zet hem uit)."""
    s = settings.model_copy(update={"setup_code": ""})
    app.dependency_overrides[get_settings] = lambda: s
    return s


async def test_zonder_code_geen_beheerder(client, met_code):
    st = (await client.get("/api/v1/auth/status")).json()
    assert st == {"setup_required": True, "setup_code_required": True}
    r = await client.post("/api/v1/auth/setup", json=ADMIN)
    assert r.status_code == 403 and r.json()["detail"]["code"] == "setup_code_wrong"
    r = await client.post("/api/v1/auth/setup", json={**ADMIN, "setup_code": "AAAA-BBBB-CCCC"})
    assert r.status_code == 403
    r = await client.get("/api/v1/auth/status", headers={"Accept-Language": "en"})
    assert r.json()["setup_required"] is True


async def test_met_de_code_uit_het_log(client, met_code, caplog):
    code = await setupcode.announce(met_code)
    assert code and code in caplog.text
    # Dezelfde code bij een tweede start (of een tweede proces), en ook via de CLI
    assert await setupcode.announce(met_code) == code
    # Kleine letters en zonder streepjes mag ook
    loose = code.replace("-", "").lower()
    r = await client.post("/api/v1/auth/setup", json={**ADMIN, "setup_code": loose})
    assert r.status_code == 201, r.text
    st = (await client.get("/api/v1/auth/status")).json()
    assert st == {"setup_required": False, "setup_code_required": False}
    # Op: geen code meer, en een tweede setup kan niet
    assert await setupcode.announce(met_code) is None
    r = await client.post("/api/v1/auth/setup", json={**ADMIN, "setup_code": code})
    assert r.status_code == 409


async def test_vaste_code_uit_de_omgeving(client, settings):
    s = settings.model_copy(update={"setup_code": "mijn-code-123"})
    app.dependency_overrides[get_settings] = lambda: s
    r = await client.post("/api/v1/auth/setup", json={**ADMIN, "setup_code": "fout"})
    assert r.status_code == 403
    r = await client.post("/api/v1/auth/setup", json={**ADMIN, "setup_code": "MIJN-CODE-123"})
    assert r.status_code == 201
