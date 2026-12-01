"""De teller van foute wachtwoorden per account (BACKLOG punt 3, app/loginguard.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import loginguard
from app.db import get_engine
from app.models import LoginGuard
from app.security import RateLimiter
from tests.conftest import ADMIN

pytestmark = pytest.mark.anyio
LOGIN = "/api/v1/auth/login"
GOOD = {"email": ADMIN["email"], "password": ADMIN["password"]}
BAD = {"email": ADMIN["email"], "password": "fout-fout-fout"}


@pytest.fixture
def no_ip_limit(monkeypatch):
    # Alleen de teller per account: de limiet per IP zou eerder ingrijpen
    monkeypatch.setattr(RateLimiter, "enabled", False)


def test_lock_time() -> None:
    assert loginguard.lock_time(loginguard.FREE) == timedelta(minutes=1)
    assert loginguard.lock_time(loginguard.FREE + 3) == timedelta(minutes=8)
    assert loginguard.lock_time(loginguard.FREE + 40) == loginguard.MAX_LOCK


async def test_lock_after_free_attempts(client, admin, settings, no_ip_limit):
    for _ in range(loginguard.FREE - 1):
        assert (await client.post(LOGIN, json=BAD)).status_code == 401
    # Nog niet op slot: het goede wachtwoord werkt en zet de teller op nul
    assert (await client.post(LOGIN, json=GOOD)).status_code == 200
    for _ in range(loginguard.FREE):
        assert (await client.post(LOGIN, json=BAD)).status_code == 401
    # Op slot: het goede wachtwoord hoort dat (429), een fout wachtwoord niet (401, zoals een
    # adres zonder account)
    r = await client.post(LOGIN, json=GOOD)
    assert r.status_code == 429 and r.json()["detail"]["code"] == "login_locked"
    assert int(r.headers["Retry-After"]) <= 60
    assert (await client.post(LOGIN, json=BAD)).status_code == 401
    nobody = {"email": "niemand@example.nl", "password": "fout-fout-fout"}
    assert (await client.post(LOGIN, json=nobody)).status_code == 401

    # Fouten tijdens het slot tellen niet mee
    from sqlalchemy.ext.asyncio import async_sessionmaker

    maker = async_sessionmaker(get_engine(settings), expire_on_commit=False)
    async with maker() as session:
        row = await session.scalar(select(LoginGuard))
        assert row.failures == loginguard.FREE
        # Het slot is voorbij: het goede wachtwoord werkt weer en de teller gaat op nul
        row.locked_until = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
    assert (await client.post(LOGIN, json=GOOD)).status_code == 200
    async with maker() as session:
        row = await session.scalar(select(LoginGuard))
        assert row.failures == 0 and row.locked_until is None
