"""De wacht op de event loop (app/loopwatch.py) en het pad van een traag antwoord in de log (8/12:
"naar Plugins en alles blijft laden, geen fouten in de log")."""

from __future__ import annotations

import asyncio
import logging
import time

import pytest

from app import loopwatch
from app.main import log_path

pytestmark = pytest.mark.anyio


def blocking_call_in_the_loop(seconds: float) -> None:
    time.sleep(seconds)  # zoals een aanroep zonder await die op een hangende mount wacht


async def test_een_stilstaande_loop_komt_met_zijn_stack_in_de_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="platform.loop")
    watch = loopwatch.LoopWatch(asyncio.get_running_loop(), heartbeat=0.05, stall=0.2, again=0.5)
    watch.start()
    try:
        await asyncio.sleep(0.2)
        blocking_call_in_the_loop(0.8)
        await asyncio.sleep(0.3)  # de loop tikt weer
    finally:
        watch.stop()
    lines = [r.getMessage() for r in caplog.records if r.name == "platform.loop"]
    stalls = [line for line in lines if "staat al" in line]
    # Eén keer bij het stilvallen en één keer na `again`: allebei met de plek die blokkeert
    assert len(stalls) == 2, lines
    assert all("blocking_call_in_the_loop" in line for line in stalls)
    assert any("loopt weer" in line for line in lines)
    assert watch.stalls == 1


async def test_een_loop_die_doorloopt_geeft_niets(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger="platform.loop")
    watch = loopwatch.LoopWatch(asyncio.get_running_loop(), heartbeat=0.05, stall=0.3)
    watch.start()
    try:
        for _ in range(10):
            await asyncio.sleep(0.05)
    finally:
        watch.stop()
    assert not [r for r in caplog.records if r.name == "platform.loop"]
    assert watch.stalls == 0


def test_log_path_laat_ids_en_bestandsnamen_weg() -> None:
    assert log_path("/api/v1/admin/plugins") == "/api/v1/admin/plugins"
    assert (
        log_path("/api/v1/files/0d9c7c1e-1b2a-4c3d-8e9f-0a1b2c3d4e5f/children")
        == "/api/v1/files/{id}/children"
    )
    assert log_path("/api/v1/x/" + "a" * 60) == "/api/v1/x/{id}"
    # WebDAV en de web-app: alleen het eerste stuk (daar staan bestandsnamen in)
    assert log_path("/dav/files/jonas/Geheim plan.docx") == "/dav"
    assert log_path("/beheer/plugins") == "/beheer"
