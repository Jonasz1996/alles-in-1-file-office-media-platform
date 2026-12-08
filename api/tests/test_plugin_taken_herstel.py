"""Plugintaken die een korte storing overleven (8-12: NFS/SMB met de database even weg,
Synchroniseren zonder rechten op data_dir/sync in het cluster)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app import plugins
from app.main import app
from app.plugins import runtime

pytestmark = pytest.mark.anyio

_calls = {"n": 0}


async def flaky(_settings) -> None:
    """Eerste keer: weigert de database; daarna draait hij gewoon."""
    _calls["n"] += 1
    if _calls["n"] == 1:
        raise ConnectionRefusedError(111, "Connect call failed ('192.168.10.144', 5432)")
    await asyncio.sleep(3600)


async def test_fout_van_een_taak_verdwijnt_als_hij_weer_draait(monkeypatch, settings):
    monkeypatch.setattr(runtime, "RETRY_S", 0.01)
    monkeypatch.setattr(runtime, "HEALTHY_S", 0.05)
    monkeypatch.setattr(runtime, "load", lambda ref: flaky)
    _calls["n"] = 0
    r = runtime.Runtime(app, settings)
    task = asyncio.create_task(r._guarded("nas-nfs", "app.nas.nfs:serve"))
    try:
        for _ in range(100):
            if "nas-nfs" in r.failures:
                break
            await asyncio.sleep(0.005)
        assert "5432" in r.failures["nas-nfs"]
        await asyncio.sleep(0.2)
        assert "nas-nfs" not in r.failures
        assert _calls["n"] == 2
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_stand_lezen_zonder_database_geeft_none():
    class Down:
        async def __aenter__(self):
            raise ConnectionRefusedError(111, "Connect call failed")

        async def __aexit__(self, *a):
            return False

    assert await plugins.read_or_none(lambda: Down()) is None


async def test_state_dir_valt_terug_op_plugins(settings, tmp_path, monkeypatch):
    data = tmp_path / "data"
    (data / "plugins").mkdir(parents=True)
    (data / "bestaat").mkdir()
    monkeypatch.setattr(settings, "data_dir", data)
    real = Path.mkdir

    def mkdir(self, *a, **k):  # zoals in het cluster: de datamap is van root
        if self.parent == data:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "mkdir", mkdir)
    assert plugins.state_dir(settings, "bestaat") == data / "bestaat"
    assert plugins.state_dir(settings, "sync") == data / "plugins" / "_data" / "sync"
    assert (data / "plugins" / "_data" / "sync").is_dir()
    monkeypatch.setattr(Path, "mkdir", real)
    assert plugins.state_dir(settings, "nieuw") == data / "nieuw"
