"""Een echte Syncthing voor de tests van plugin sync (tests/test_sync_syncthing.py): in een eigen
map, alleen op 127.0.0.1, zonder ontdekking, relays of updates, met de REST API."""

from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import signal
import socket
import subprocess
import time
from pathlib import Path

import httpx

BINARY = os.environ.get("SYNCTHING_BIN") or shutil.which("syncthing")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Syncthing:
    def __init__(self, home: Path, binary: str | None = None) -> None:
        self.home = home
        self.binary = binary or BINARY
        self.port = free_port()
        self.gui = free_port()
        self.key = secrets.token_hex(16)
        self.proc: subprocess.Popen | None = None
        self.id = ""
        self.http = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{self.gui}",
            headers={"X-API-Key": self.key},
            timeout=20,
            trust_env=False,
        )

    def _spawn(self) -> None:
        assert self.binary
        self.home.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "STNOUPGRADE": "1", "STNODEFAULTFOLDER": "1", "HOME": str(self.home)}
        subprocess.run(
            [self.binary, "generate", f"--home={self.home}", "--no-default-folder"],
            check=True, capture_output=True, env=env,
        )  # fmt: skip
        with open(self.home / "syncthing.log", "wb") as log:
            self.proc = subprocess.Popen(
                [self.binary, "serve", f"--home={self.home}", "--no-browser", "--no-restart",
                 f"--gui-address=127.0.0.1:{self.gui}", f"--gui-apikey={self.key}"],
                stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True,
            )  # fmt: skip

    async def start(self) -> None:
        await asyncio.to_thread(self._spawn)
        for _ in range(200):
            try:
                r = await self.http.get("/rest/system/status")
                if r.status_code == 200:
                    self.id = r.json()["myID"]
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError("Syncthing start niet: " + self.log()[-2000:])
        r = await self.http.patch("/rest/config/options", json={
            "listenAddresses": [f"tcp://127.0.0.1:{self.port}"],
            "globalAnnounceEnabled": False, "localAnnounceEnabled": False,
            "relaysEnabled": False, "natEnabled": False, "urAccepted": -1,
            "crashReportingEnabled": False, "autoUpgradeIntervalH": 0,
            "reconnectionIntervalS": 2, "progressUpdateIntervalS": 1,
        })  # fmt: skip
        assert r.status_code == 200, r.text

    def log(self) -> str:
        try:
            return (self.home / "syncthing.log").read_text(errors="replace")
        except OSError:
            return ""

    async def stop(self) -> None:
        await self.http.aclose()
        if self.proc is not None and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(self.proc.pid, signal.SIGKILL)

    async def add_device(self, device_id: str, address: str, name: str = "platform") -> None:
        r = await self.http.put(f"/rest/config/devices/{device_id}", json={
            "deviceID": device_id, "name": name, "addresses": [address],
            "compression": "metadata",
        })  # fmt: skip
        assert r.status_code == 200, r.text

    async def pause_device(self, device_id: str, paused: bool) -> None:
        r = await self.http.patch(f"/rest/config/devices/{device_id}", json={"paused": paused})
        assert r.status_code == 200, r.text

    async def add_folder(
        self, folder_id: str, path: Path, devices: list[str], type: str = "sendreceive", **extra
    ) -> None:
        await asyncio.to_thread(path.mkdir, parents=True, exist_ok=True)
        r = await self.http.put(f"/rest/config/folders/{folder_id}", json={
            "id": folder_id, "label": folder_id, "path": str(path), "type": type,
            "devices": [{"deviceID": d} for d in devices], "rescanIntervalS": 3600,
            "fsWatcherEnabled": True, "fsWatcherDelayS": 1, **extra,
        })  # fmt: skip
        assert r.status_code == 200, r.text

    async def scan(self, folder_id: str) -> None:
        await self.http.post("/rest/db/scan", params={"folder": folder_id})

    async def completion(self, folder_id: str, device_id: str) -> dict:
        r = await self.http.get(
            "/rest/db/completion", params={"folder": folder_id, "device": device_id}
        )
        return r.json() if r.status_code == 200 else {}

    async def status(self, folder_id: str) -> dict:
        r = await self.http.get("/rest/db/status", params={"folder": folder_id})
        return r.json() if r.status_code == 200 else {}

    async def connections(self) -> dict:
        r = await self.http.get("/rest/system/connections")
        return r.json().get("connections", {}) if r.status_code == 200 else {}

    async def pending_folders(self) -> dict:
        r = await self.http.get("/rest/cluster/pending/folders")
        return r.json() if r.status_code == 200 else {}

    async def pending_devices(self) -> dict:
        r = await self.http.get("/rest/cluster/pending/devices")
        return r.json() if r.status_code == 200 else {}

    async def errors(self, folder_id: str) -> list:
        r = await self.http.get("/rest/folder/errors", params={"folder": folder_id})
        return (r.json() or {}).get("errors") or [] if r.status_code == 200 else []


async def until(check, seconds: float = 60.0, step: float = 0.5, what: str = "") -> object:
    """Wacht tot check() (sync of async) iets waars geeft; anders een AssertionError."""
    end = time.monotonic() + seconds
    last = None
    while time.monotonic() < end:
        last = check()
        if asyncio.iscoroutine(last):
            last = await last
        if last:
            return last
        await asyncio.sleep(step)
    raise AssertionError(f"niet gelukt binnen {seconds}s: {what} (laatste: {last!r})")
