"""Achtergrondwerk op één node (BACKLOG punt 45): app/singleton.py."""

from __future__ import annotations

import pytest

from app import reminders, singleton, subscriptions
from app.db import get_engine

pytestmark = pytest.mark.anyio


def test_vaste_sleutel():
    assert singleton.key_of("agenda-abonnementen") == singleton.key_of("agenda-abonnementen")
    assert singleton.key_of("agenda-abonnementen") != singleton.key_of("agenda-herinneringen")
    assert -(2**63) <= singleton.key_of("x") < 2**63


async def test_een_ronde_tegelijk(settings):
    """Op PostgreSQL krijgt maar één de ronde (zoals een tweede node); daarna weer wie wil. Op
    SQLite (één node) is elke ronde van jezelf."""
    pg = get_engine(settings).dialect.name == "postgresql"
    async with singleton.once(settings, "test") as first:
        assert first
        async with singleton.once(settings, "test") as second:
            assert second is not pg
        async with singleton.once(settings, "iets anders") as other:
            assert other
    async with singleton.once(settings, "test") as again:
        assert again


async def test_bezet_dan_overslaan(settings, monkeypatch):
    """Een andere node is bezig: de ronde van abonnementen en herinneringen doet niets."""
    if get_engine(settings).dialect.name != "postgresql":
        pytest.skip("alleen PostgreSQL heeft meer nodes")
    called = []

    async def spy(*_a, **_k):
        called.append(1)
        return 1

    monkeypatch.setattr(subscriptions, "_refresh_due", spy)
    monkeypatch.setattr(reminders, "_run_once", spy)
    async with singleton.once(settings, "agenda-abonnementen"):
        async with singleton.once(settings, "agenda-herinneringen"):
            assert await subscriptions.refresh_due(settings) == 0
            assert await reminders.run_once(settings) == 0
    assert called == []
    assert await subscriptions.refresh_due(settings) == 1
    assert await reminders.run_once(settings) == 1
