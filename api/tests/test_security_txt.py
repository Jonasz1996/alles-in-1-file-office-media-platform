"""/.well-known/security.txt (RFC 9116, pentest 13/12): zonder login, met Contact en Expires."""

from datetime import UTC, datetime, timedelta

import pytest

from app.config import get_settings

pytestmark = pytest.mark.anyio


def _velden(text: str) -> dict[str, str]:
    return dict(line.split(": ", 1) for line in text.strip().splitlines())


async def test_security_txt_standaard(client):
    r = await client.get("/.well-known/security.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    v = _velden(r.text)
    assert v["Contact"].endswith("/security/advisories/new")
    assert v["Contact"].startswith("https://github.com/")
    exp = datetime.fromisoformat(v["Expires"].replace("Z", "+00:00"))
    nu = datetime.now(UTC)
    assert nu + timedelta(days=30) < exp < nu + timedelta(days=365)


async def test_security_txt_eigen_contact(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "security_contact", "security@example.org")
    r = await client.get("/.well-known/security.txt")
    assert _velden(r.text)["Contact"] == "mailto:security@example.org"
