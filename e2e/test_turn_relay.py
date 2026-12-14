"""De eigen TURN-server (infra/turn/turn.py, plugin gesprekken): Chromium belt via de relay, over
UDP en over TCP (iceTransportPolicy relay: alleen via TURN), en een fout wachtwoord komt er niet
in. Los van de testserver: turn.py draait als subproces op een vrije poort."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from conftest import chromium_path

pytestmark = pytest.mark.p6

TURN = Path(__file__).resolve().parents[1] / "infra" / "turn" / "turn.py"

PAIR = """async ([url, user, cred]) => {
  const cfg = {
    iceServers: [{ urls: [url], username: user, credential: cred }],
    iceTransportPolicy: "relay",
  };
  const a = new RTCPeerConnection(cfg), b = new RTCPeerConnection(cfg);
  a.onicecandidate = (e) => e.candidate && b.addIceCandidate(e.candidate);
  b.onicecandidate = (e) => e.candidate && a.addIceCandidate(e.candidate);
  const ch = a.createDataChannel("x");
  const got = new Promise((res, rej) => {
    b.ondatachannel = (e) => (e.channel.onmessage = (m) => res(m.data));
    setTimeout(() => rej(new Error("geen verbinding")), 10000);
  });
  ch.onopen = () => ch.send("hallo via turn");
  const o = await a.createOffer();
  await a.setLocalDescription(o);
  await b.setRemoteDescription(o);
  const an = await b.createAnswer();
  await b.setLocalDescription(an);
  await a.setRemoteDescription(an);
  const msg = await got;
  const kinds = [];
  (await a.getStats()).forEach(
    (s) => s.type === "local-candidate" && kinds.push(s.candidateType + "/" + s.relayProtocol)
  );
  return [msg, kinds];
}"""


def _free() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def turn() -> Iterator[int]:
    port = _free()
    env = {
        **os.environ,
        "TURN_SECRET": "geheim",
        "TURN_RELAY_IP": "127.0.0.1",
        "TURN_LISTEN": "127.0.0.1",
        "TURN_PORT": str(port),
        "TURN_MIN_PORT": "50100",
        "TURN_MAX_PORT": "50150",
    }
    proc = subprocess.Popen([sys.executable, "-I", str(TURN)], env=env)
    try:
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        yield port
    finally:
        proc.terminate()
        proc.wait(5)


def test_relay_udp_en_tcp(pw: Any, turn: int) -> None:
    user = f"{int(time.time()) + 3600}:test"
    cred = base64.b64encode(hmac.new(b"geheim", user.encode(), hashlib.sha1).digest()).decode()
    browser = pw.chromium.launch(executable_path=chromium_path(), args=["--no-proxy-server"])
    try:
        page = browser.new_page()
        for transport in ("udp", "tcp"):
            url = f"turn:127.0.0.1:{turn}?transport={transport}"
            msg, kinds = page.evaluate(PAIR, [url, user, cred])
            assert msg == "hallo via turn"
            assert f"relay/{transport}" in kinds
        with pytest.raises(Exception, match="geen verbinding"):
            page.evaluate(PAIR, [f"turn:127.0.0.1:{turn}", user, "fout"])
        # Verlopen gegevens werken ook niet
        old = f"{int(time.time()) - 10}:test"
        old_cred = base64.b64encode(
            hmac.new(b"geheim", old.encode(), hashlib.sha1).digest()
        ).decode()
        with pytest.raises(Exception, match="geen verbinding"):
            page.evaluate(PAIR, [f"turn:127.0.0.1:{turn}", old, old_cred])
    finally:
        browser.close()
