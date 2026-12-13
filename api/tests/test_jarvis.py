"""Jarvis (plugin jarvis; app/jarvis.py, routers/jarvis.py, docs/jarvis.md) en de spraakdienst
(infra/spraak/spraak.py). Een nep-spraakdienst in hetzelfde proces."""

from __future__ import annotations

import importlib.util
import json
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app import jarvis
from app.main import _permissions_policy
from app.plugins import catalog
from tests.test_assistent import _aan, _lines, ollama, rt  # noqa: F401 (fixtures)

pytestmark = pytest.mark.anyio
API = "/api/v1/jarvis"
PLUGINS = "/api/v1/admin/plugins"
TOKEN = "geheim-token"
SPRAAK = Path(__file__).resolve().parents[2] / "infra" / "spraak" / "spraak.py"


def wav(seconds: float, rate: int = 16_000, channels: int = 1, bits: int = 16) -> bytes:
    n = int(seconds * rate) * channels * bits // 8
    head = b"RIFF" + struct.pack("<I", 36 + n) + b"WAVE"
    head += b"fmt " + struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * channels * bits // 8,
                                  channels * bits // 8, bits)  # fmt: skip
    return head + b"data" + struct.pack("<I", n) + b"\0" * n


class Fake:
    def __init__(self):
        self.replies: list[dict] = [{"text": " Hé Jarvis ", "language": "nl"}]
        self.calls: list[dict] = []
        self.tts = True
        self.ready = True


@pytest.fixture
def spraak():
    fake = Fake()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, data: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _ok(self):
            if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                self._send(401, b"{}")
                return False
            return True

        def do_GET(self):
            if not self._ok():
                return
            body = {"stt": fake.ready, "tts": fake.tts, "model": "small-q5_1"}
            self._send(200, json.dumps(body).encode())

        def do_POST(self):
            if not self._ok():
                return
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path.startswith("/stt"):
                fake.calls.append({"path": self.path, "size": len(raw)})
                reply = fake.replies.pop(0) if len(fake.replies) > 1 else fake.replies[0]
                return self._send(200, json.dumps(reply).encode())
            if self.path == "/tts":
                fake.calls.append({"path": "/tts", **json.loads(raw)})
                if not fake.tts:
                    return self._send(404, b'{"error":"voice"}')
                return self._send(200, wav(0.2), "audio/wav")
            self._send(404, b"{}")

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield fake, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


async def _jarvis_aan(client, headers, url, **extra):
    assert (await client.get(f"{API}/status", headers=headers)).status_code == 404  # uit
    r = await client.post(f"{PLUGINS}/jarvis/enable", headers=headers)
    assert r.status_code == 200, r.text
    values = {"url": url, "token": TOKEN, **extra}
    r = await client.put(f"{PLUGINS}/jarvis/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text


# --- pure stukjes -------------------------------------------------------------------------------


def test_manifest():
    p = catalog.by_id()["jarvis"]
    assert p.menu == "jarvis" and p.off_by_default and not p.default_on
    assert p.requires == ("assistent",)
    assert not p.migrations and not p.tasks  # niets bewaard
    assert {o.key for o in p.options} >= {"url", "token", "naam", "talen", "opvolgen_s"}
    assert next(o for o in p.options if o.key == "token").kind == "secret"


def test_config():
    cfg = jarvis.config({})
    assert cfg.name == "Jarvis" and cfg.langs == ("nl", "en") and cfg.follow_s == 8
    assert cfg.voice("nl") == "nl_BE-nathalie-medium" and cfg.voice("en") == "en_GB-alan-medium"
    state = {
        "jarvis": {
            "options": {
                "naam": "  Friday ",
                "talen": "en; nl, fr",
                "stem_nl": "../../etc",
                "stem_en": "en_US-ryan-high",
                "opvolgen_s": "500",
                "url": "ftp://x",
            }
        }
    }
    cfg = jarvis.config(state)
    assert cfg.name == "Friday" and cfg.langs == ("en", "nl") and cfg.follow_s == 60
    assert cfg.voice("nl") == "nl_BE-nathalie-medium"  # geen pad als stem
    assert cfg.voice("en") == "en_US-ryan-high" and cfg.url == ""
    assert jarvis.config({"jarvis": {"options": {"naam": "<script>"}}}).name == "Jarvis"
    assert jarvis.parse_langs("") == ("nl", "en")


def test_wav_controleren():
    assert jarvis.check_wav(wav(2), 6) == pytest.approx(2)
    for bad in (b"", b"RIFF0000WAVE", wav(1, rate=44_100), wav(1, channels=2), wav(1, bits=8)):
        with pytest.raises(jarvis.SpeechError) as e:
            jarvis.check_wav(bad, 6)
        assert e.value.code == "audio"
    with pytest.raises(jarvis.SpeechError) as e:
        jarvis.check_wav(wav(8), 6)
    assert e.value.code == "too_long" and e.value.status == 413


def test_microfoon_alleen_met_jarvis_of_gesprekken():
    assert b"microphone=()" in _permissions_policy(False, False)[1]
    assert b"camera=(), microphone=(self)" in _permissions_policy(False, False, True)[1]
    assert b"camera=(self), microphone=(self)" in _permissions_policy(True, False, True)[1]


def test_spreekregels():
    nl = jarvis.voice_prompt("Jarvis", "nl")
    assert "je heet Jarvis" in nl and "Nederlands" in nl and "Geen opmaak" in nl
    assert "Engels" in jarvis.voice_prompt("Jarvis", "en")


# --- de spraakdienst zelf (infra/spraak/spraak.py) ----------------------------------------------


def _spraak_module():
    spec = importlib.util.spec_from_file_location("spraak_dienst", SPRAAK)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_spraakdienst_stukjes(monkeypatch):
    sp = _spraak_module()
    assert sp.voice_url("nl_BE-nathalie-medium", ".onnx").endswith(
        "/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx"
    )
    with pytest.raises(ValueError):
        sp.voice_url("../x", ".onnx")
    assert sp.lang_code("dutch") == "nl" and sp.lang_code("english") == "en"
    assert sp.lang_code("nl") == "nl"
    assert sp.wav_seconds(wav(1.5)) == pytest.approx(1.5)
    body, ctype = sp.multipart({"language": "nl"}, b"RIFFdata")
    boundary = ctype.split("boundary=")[1]
    assert body.count(boundary.encode()) == 3 and b'name="file"' in body and b"RIFFdata" in body
    monkeypatch.setattr(sp, "TOKEN", "abc")
    assert sp.authorized("Bearer abc") and not sp.authorized("Bearer abd")
    assert not sp.authorized(None)
    monkeypatch.setattr(sp, "TOKEN", "")
    assert not sp.authorized("Bearer ")  # zonder token nooit open


# --- via de API ---------------------------------------------------------------------------------


async def test_uit_aan_en_status(client, admin, settings, rt, ollama, spraak):  # noqa: F811
    headers, _ = admin
    _, ollama_url = ollama
    fake, url = spraak
    # Jarvis bouwt op de assistent: zonder de assistent staat hij niet echt aan
    r = await client.post(f"{PLUGINS}/jarvis/enable", headers=headers)
    assert r.status_code == 200 and r.json()["active"] is False, r.text
    await client.post(f"{PLUGINS}/jarvis/disable", headers=headers)
    await _aan(client, headers, ollama_url)
    await _jarvis_aan(client, headers, url)
    r = await client.get(f"{API}/status", headers=headers)
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["naam"] == "Jarvis" and st["stt"] and st["voorlezen_server"]
    assert st["talen"] == ["nl", "en"] and st["model"] == "small-q5_1"
    r = await client.get("/api/v1/health", headers=headers)
    assert "microphone=(self)" in r.headers.get("permissions-policy", "")

    # Een verkeerd token: een duidelijke fout, geen crash
    r = await client.put(
        f"{PLUGINS}/jarvis/options", json={"values": {"url": url, "token": "fout"}}, headers=headers
    )
    assert r.status_code == 200
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["error"]["code"] == "jarvis_token" and not st["voorlezen_server"]


async def test_spraak_naar_tekst(client, admin, settings, rt, ollama, spraak):  # noqa: F811
    headers, _ = admin
    _, ollama_url = ollama
    fake, url = spraak
    await _aan(client, headers, ollama_url)
    await _jarvis_aan(client, headers, url)
    h = {**headers, "Content-Type": "audio/wav"}

    r = await client.post(f"{API}/stt?doel=wek", content=wav(1.2), headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Hé Jarvis", "language": "nl"}
    assert "prompt=Jarvis" in fake.calls[-1]["path"]  # de naam als hint

    # Een vraag in een taal die Jarvis niet kent: nog eens in de eerste taal
    fake.replies = [{"text": "wat is die weer", "language": "af"}, {"text": "wat is het weer"}]
    r = await client.post(f"{API}/stt?doel=vraag", content=wav(2), headers=h)
    assert r.json() == {"text": "wat is het weer", "language": "nl"}
    assert "lang=nl" in fake.calls[-1]["path"]

    # Te lang, geen WAV, verkeerd formaat
    r = await client.post(f"{API}/stt?doel=wek", content=wav(8), headers=h)
    assert r.status_code == 413 and r.json()["detail"]["code"] == "jarvis_too_long"
    r = await client.post(f"{API}/stt", content=b"nee", headers=h)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "jarvis_audio"
    r = await client.post(f"{API}/stt", content=wav(1, rate=48_000), headers=h)
    assert r.status_code == 422
    r = await client.post(f"{API}/stt?lang=de", content=wav(1), headers=h)
    assert r.status_code == 422


async def test_voorlezen(client, admin, settings, rt, ollama, spraak):  # noqa: F811
    headers, _ = admin
    _, ollama_url = ollama
    fake, url = spraak
    await _aan(client, headers, ollama_url)
    await _jarvis_aan(client, headers, url, stem_en="en_US-ryan-high")
    r = await client.post(
        f"{API}/tts", json={"text": "Good  evening.", "lang": "en"}, headers=headers
    )
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert r.content.startswith(b"RIFF")
    assert fake.calls[-1] == {"path": "/tts", "text": "Good evening.", "voice": "en_US-ryan-high"}
    fake.tts = False
    r = await client.post(f"{API}/tts", json={"text": "Hallo", "lang": "nl"}, headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "jarvis_no_tts"
    # Voorlezen door de browser gekozen: de dienst wordt niet gevraagd
    fake.tts = True
    n = len(fake.calls)
    await client.put(
        f"{PLUGINS}/jarvis/options",
        json={"values": {"url": url, "token": TOKEN, "stem_server": False}},
        headers=headers,
    )
    r = await client.post(f"{API}/tts", json={"text": "Hallo"}, headers=headers)
    assert r.status_code == 404 and len(fake.calls) == n


async def test_niet_ingesteld_en_gast(client, admin, settings, rt, ollama):  # noqa: F811
    headers, _ = admin
    _, ollama_url = ollama
    await _aan(client, headers, ollama_url)
    r = await client.post(f"{PLUGINS}/jarvis/enable", headers=headers)
    assert r.status_code == 200, r.text
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["error"]["code"] == "jarvis_not_configured" and not st["stt"]
    r = await client.post(
        f"{API}/stt", content=wav(1), headers={**headers, "Content-Type": "audio/wav"}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "jarvis_not_configured"


async def test_gesprek_met_stem(client, admin, settings, rt, ollama, spraak):  # noqa: F811
    fake_ai, ollama_url = ollama
    headers, _ = admin
    _, url = spraak
    await _aan(client, headers, ollama_url)
    body = {"messages": [{"role": "user", "content": "Hoe laat is het?"}], "stem": "nl"}
    # Jarvis uit: de stem verandert niets
    r = await client.post("/api/v1/assistent/chat", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert "Spraak:" not in fake_ai.bodies[-1]["messages"][0]["content"]
    await _jarvis_aan(client, headers, url, naam="Friday")
    r = await client.post("/api/v1/assistent/chat", json=body, headers=headers)
    assert [e["type"] for e in _lines(r.text)][-1] == "done"
    system = fake_ai.bodies[-1]["messages"][0]["content"]
    assert "Spraak: je heet Friday" in system and "Nederlands" in system
    assert "options" not in fake_ai.bodies[-1]  # nooit iets dat het model opnieuw laadt
    r = await client.post("/api/v1/assistent/chat", json={**body, "stem": "en"}, headers=headers)
    assert "in het Engels" in fake_ai.bodies[-1]["messages"][0]["content"]
