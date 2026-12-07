"""AI-assistent (plugin assistent; app/assistent.py, routers/assistent.py, docs/assistent.md).
Een nep-Ollama in hetzelfde proces: /api/ps, /api/show en een stromende /api/chat."""

from __future__ import annotations

import asyncio
import io
import json
import threading
import time
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import assistent as ai
from app.assistent_tools import TOOLS, active, for_model, for_web
from app.main import app
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
API = "/api/v1/assistent"
PLUGINS = "/api/v1/admin/plugins"


class Fake:
    def __init__(self):
        self.models = [
            {
                "name": "qwen2.5vl:7b",
                "model": "qwen2.5vl:7b",
                "expires_at": "2318-01-01T00:00:00.123456789+01:00",
            }
        ]
        self.caps = ["completion", "vision", "tools"]
        self.reply: list[dict] = [
            {"message": {"content": "Hallo"}},
            {"message": {"content": " Jonas"}},
            {"done": True},
        ]
        self.bodies: list[dict] = []
        self.delay = 0.0
        self.busy = False


@pytest.fixture
def ollama():
    fake = Fake()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/api/ps":
                return self._json({"models": fake.models})
            self._json({"error": "nee"}, 404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/show":
                return self._json({"capabilities": fake.caps})
            if self.path == "/api/chat" and fake.busy:
                return self._json({"error": "server busy, please try again"}, 503)
            if self.path == "/api/chat":
                fake.bodies.append(body)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                time.sleep(fake.delay)
                for part in fake.reply:
                    self.wfile.write((json.dumps(part) + "\n").encode())
                    self.wfile.flush()
                return None
            self._json({"error": "nee"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    ai.forget()
    yield fake, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    ai.forget()


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _aan(client, headers, url, **extra):
    assert (await client.get(f"{API}/status", headers=headers)).status_code == 404  # uit
    r = await client.post(f"{PLUGINS}/assistent/enable", headers=headers)
    assert r.status_code == 200, r.text
    values = {"url": url, **extra}
    r = await client.put(f"{PLUGINS}/assistent/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text


def _lines(text: str) -> list[dict]:
    return [json.loads(x) for x in text.splitlines() if x.strip()]


# --- pure stukjes -------------------------------------------------------------------------------


def test_manifest():
    p = catalog.by_id()["assistent"]
    assert p.builtin and not p.default_on and p.off_by_default
    assert not p.migrations and not p.tasks
    assert {o.key for o in p.options} >= {"url", "model", "laden_toestaan", "pauzevensters"}
    assert next(o for o in p.options if o.key == "url").default == ai.DEFAULT_URL


def test_keep_alive_nooit_korter():
    now = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)
    assert ai.keep_alive_for({"expires_at": "2318-01-01T00:00:00.5+01:00"}, now) == -1
    in_1h = (now + timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    assert ai.keep_alive_for({"expires_at": in_1h}, now) == "3600s"
    soon = (now + timedelta(seconds=20)).isoformat()
    assert ai.keep_alive_for({"expires_at": soon}, now) == "300s"  # minstens de standaard
    assert ai.keep_alive_for({}, now) == "300s"
    exp = ai.parse_expiry("2026-12-07T13:05:00.123456789+01:00")
    assert exp == datetime(2026, 12, 7, 12, 5, 0, 123456, tzinfo=UTC)


def test_model_kiezen_laadt_nooit_een_ander():
    base = ai.config({})
    loaded = [{"name": "qwen3:8b", "expires_at": ""}]
    assert ai.choose(base, loaded).model == "qwen3:8b"
    with pytest.raises(ai.AssistError) as e:
        ai.choose(base, [])
    assert e.value.code == "not_loaded"
    want = ai.Config(**{**base.__dict__, "model": "qwen3"})
    with pytest.raises(ai.AssistError) as e:
        ai.choose(want, [{"name": "llama3:8b"}])
    assert e.value.code == "other_model"
    with pytest.raises(ai.AssistError):
        ai.choose(want, [])
    load = ai.Config(**{**want.__dict__, "may_load": True})
    assert ai.choose(load, []).loaded is False
    assert ai.choose(want, [{"name": "qwen3:latest"}]).model == "qwen3:latest"


def test_pauzevensters():
    assert ai.parse_pauses("20-35, 45-60;x;70-80;5-5") == ((20, 35), (45, 60))
    at = datetime(2026, 12, 7, 14, 25)
    assert ai.pause_until(((20, 35),), at) == datetime(2026, 12, 7, 14, 35)
    assert ai.pause_until(((45, 60),), datetime(2026, 12, 7, 14, 50)) == datetime(
        2026, 12, 7, 15, 0
    )
    assert ai.pause_until(((20, 35),), datetime(2026, 12, 7, 14, 35)) is None


def test_tools_lijst():
    names = [t.name for t in TOOLS]
    assert len(names) == len(set(names))
    zonder_agenda = {t.name for t in active(set())}
    assert "agenda_afspraak_maken" not in zonder_agenda and "zoeken" in zonder_agenda
    # Elke schrijfactie heeft een bevestigingstekst; lezen niet
    for t in TOOLS:
        assert bool(t.confirm) == t.write, t.name
        assert t.method == "GET" or t.write, t.name
        for p in t.path.replace("{", " {").split():
            if p.startswith("{"):
                assert p.split("}")[0][1:] in {x.name for x in t.params}, t.name
    model = for_model(active({"agenda"}))
    assert model[0]["type"] == "function" and "parameters" in model[0]["function"]
    assert {t["name"] for t in for_web(active(set()))} == zonder_agenda


def test_berichten_naar_ollama():
    msgs = [
        {"role": "user", "content": "kijk", "images": [{"file_id": "abc"}]},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"name": "bekijk_bestand", "arguments": {"id": "x"}}],
        },
        {
            "role": "tool",
            "content": "ok",
            "tool_name": "bekijk_bestand",
            "images": [{"file_id": "x"}],
        },
    ]
    out = ai.to_ollama("sys", msgs, {"file:abc": "AAA", "file:x": "BBB"})
    assert out[0] == {"role": "system", "content": "sys"}
    assert out[1]["images"] == ["AAA"]
    assert out[2]["tool_calls"][0]["function"]["name"] == "bekijk_bestand"
    assert out[3]["role"] == "tool" and "images" not in out[3]
    assert out[4]["role"] == "user" and out[4]["images"] == ["BBB"]


def test_systeemprompt_met_context():
    s = ai.system_prompt(
        "Jonas",
        {"pad": "/map/1", "titel": "Foto's", "selectie": ["a.jpg", "b.jpg"], "tekst": "x" * 9000},
        "Europe/Brussels",
        datetime(2026, 12, 7, 11, 0, tzinfo=UTC),
    )
    assert "Jonas" in s and "maandag 07-12-2026 12:00" in s
    assert "a.jpg, b.jpg" in s and "/map/1" in s
    assert len(s) < 9000


def test_past_in_het_contextvenster():
    tools = for_model(active(set()))
    small = ai.budget(4096, tools)
    big = ai.budget(32768, tools)
    assert 2000 <= small < big
    msgs = [{"role": "system", "content": "s" * 100}]
    for i in range(30):
        msgs.append({"role": "user", "content": f"vraag {i} " + "x" * 400})
        msgs.append(
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": "zoeken", "arguments": {}}}],
            }
        )
        msgs.append({"role": "tool", "content": "r" * 3000})
        msgs.append({"role": "assistant", "content": "antwoord " + "y" * 300})
    out = ai.fit([dict(m) for m in msgs], small)
    assert out[0]["role"] == "system" and out[1]["role"] == "user"
    assert "vraag 29" in out[-4]["content"]  # de laatste vraag blijft
    assert sum(ai._cost(m) for m in out) <= small or len(out) <= 5
    # Past alles al: niets weg
    assert ai.fit([dict(m) for m in msgs[:5]], big) == msgs[:5]
    # Een gesprek met alleen de laatste vraag en een te lang tool-antwoord: ingekort, niet weg
    one = [
        msgs[0],
        msgs[-4],
        msgs[-3],
        {"role": "tool", "content": "r" * 40000},
        {"role": "tool", "content": "z"},
    ]
    cut = ai.fit([dict(m) for m in one], small)
    assert len(cut) == 5 and cut[3]["content"].endswith("(ingekort)")


async def test_wachtrij_om_de_beurt():
    q = ai.Queue()
    cfg = ai.Config("http://127.0.0.1:9", "", 1, 0.3, 5, 5, (), False)
    q.active = 1  # iemand anders is bezig
    lines = [json.loads(x) async for x in ai.chat(cfg, [], [], "UTC", queue=q)]
    assert lines[0] == {"type": "queue", "position": 1}
    assert lines[-1]["type"] == "error" and lines[-1]["code"] == "busy"
    assert q.line == [] and q.active == 1  # weer uit de rij


# --- via de API -------------------------------------------------------------------------------


async def test_uit_aan_status_en_gesprek(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, url)
    r = await client.get(f"{API}/status", headers=headers)
    assert r.status_code == 200, r.text
    st = r.json()
    assert st["model"] == "qwen2.5vl:7b" and st["loaded"] and st["vision"] and st["tools_ok"]
    assert "zoeken" in {t["name"] for t in st["tools"]}

    body = {"messages": [{"role": "user", "content": "Hoi"}], "context": {"pad": "/fotos"}}
    r = await client.post(f"{API}/chat", json=body, headers=headers)
    assert r.status_code == 200, r.text
    ev = _lines(r.text)
    assert [e["type"] for e in ev] == ["start", "delta", "delta", "done"]
    assert "".join(e.get("text", "") for e in ev) == "Hallo Jonas"
    sent = fake.bodies[-1]
    assert sent["model"] == "qwen2.5vl:7b" and sent["keep_alive"] == -1
    assert "options" not in sent  # nooit iets dat het model opnieuw laadt
    assert sent["messages"][0]["role"] == "system" and "/fotos" in sent["messages"][0]["content"]
    assert sent["tools"] and sent["tools"][0]["type"] == "function"


async def test_tool_aanroep_komt_terug(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, url)
    fake.reply = [
        {
            "message": {
                "content": "",
                "tool_calls": [{"function": {"name": "zoeken", "arguments": {"q": "vakantie"}}}],
            }
        },
        {"done": True},
    ]
    r = await client.post(
        f"{API}/chat", json={"messages": [{"role": "user", "content": "zoek"}]}, headers=headers
    )
    ev = _lines(r.text)
    calls = next(e for e in ev if e["type"] == "tool_calls")["calls"]
    assert calls[0]["name"] == "zoeken" and calls[0]["arguments"] == {"q": "vakantie"}


async def test_ander_model_geladen(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, url, model="qwen3:8b")
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["error"]["code"] == "other_model"
    r = await client.post(
        f"{API}/chat", json={"messages": [{"role": "user", "content": "x"}]}, headers=headers
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "assistent_other_model"
    assert fake.bodies == []  # niets naar /api/chat: nooit een ander model laden
    # Verandert het intussen (in de rij), dan meldt de stroom het zelf
    cfg = ai.Config(url, "qwen3:8b", 1, 5, 5, 5, (), False)
    lines = [json.loads(x) async for x in ai.chat(cfg, [], [], "UTC", queue=ai.Queue())]
    assert lines[-1]["type"] == "error" and lines[-1]["code"] == "other_model"
    assert fake.bodies == []


async def test_afbeelding_van_een_bestand(client, admin, settings, rt, ollama):
    from PIL import Image

    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, url)
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    buf = io.BytesIO()
    Image.new("RGB", (3000, 1500), "red").save(buf, "PNG")
    r = await client.put(
        f"/api/v1/files/{root}/upload?name=rood.png", content=buf.getvalue(), headers=headers
    )
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    body = {"messages": [{"role": "user", "content": "wat zie je", "images": [{"file_id": fid}]}]}
    r = await client.post(f"{API}/chat", json=body, headers=headers)
    assert r.status_code == 200, r.text
    img = fake.bodies[-1]["messages"][1]["images"][0]
    import base64

    with Image.open(io.BytesIO(base64.b64decode(img))) as im:
        assert im.format == "JPEG" and max(im.size) == ai.MAX_IMAGE_PX
    # Zonder vision: nette fout, niets naar het model
    fake.caps = ["completion"]
    ai.forget()
    n = len(fake.bodies)
    r = await client.post(f"{API}/chat", json=body, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "assistent_no_vision"
    assert len(fake.bodies) == n


async def test_nadenken_en_druk(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, url)
    fake.caps = ["completion", "tools", "thinking"]
    fake.reply = [{"message": {"thinking": "hmm"}}, {"message": {"content": "ok"}}, {"done": True}]
    r = await client.post(
        f"{API}/chat", json={"messages": [{"role": "user", "content": "x"}]}, headers=headers
    )
    assert [e["type"] for e in _lines(r.text)] == ["start", "thinking", "delta", "done"]
    assert fake.bodies[-1]["think"] is False  # standaard: niet nadenken (sneller)
    # Een afbeelding uit de browser (data-URL)
    import base64

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (50, 40), "blue").save(buf, "PNG")
    data = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    fake.caps = ["completion", "vision"]
    ai.forget()
    body = {"messages": [{"role": "user", "content": "kijk", "images": [{"data": data}]}]}
    r = await client.post(f"{API}/chat", json=body, headers=headers)
    assert r.status_code == 200, r.text
    sent = fake.bodies[-1]
    assert "think" not in sent and "tools" not in sent  # kan het model niet: niet meesturen
    assert len(sent["messages"][1]["images"]) == 1
    bad = {"messages": [{"role": "user", "content": "kijk", "images": [{"data": "bm9n"}]}]}
    r = await client.post(f"{API}/chat", json=bad, headers=headers)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "assistent_image"


async def test_offline_en_timeout(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, "http://127.0.0.1:9")
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["reachable"] is False and st["error"]["code"] == "offline"
    r = await client.put(
        f"{PLUGINS}/assistent/options",
        json={"values": {"url": url, "eerste_woord_s": 10}},
        headers=headers,
    )
    assert r.status_code == 200
    cfg = ai.Config(url, "", 1, 5, 0.3, 5, (), False)
    fake.delay = 1.0
    lines = [json.loads(x) async for x in ai.chat(cfg, [], [], "UTC", queue=ai.Queue())]
    assert lines[-1]["type"] == "error" and lines[-1]["code"] == "timeout"
    await asyncio.sleep(0)


async def test_rij_schuift_door_en_ollama_vol(ollama):
    fake, url = ollama
    cfg = ai.Config(url, "", 1, 10, 5, 5, (), False)
    q = ai.Queue()
    q.active = 1  # iemand anders (bv. een vraag van een andere gebruiker) is bezig
    gen = ai.chat(cfg, [{"role": "user", "content": "x"}], [], "UTC", queue=q)
    first = json.loads(await gen.__anext__())
    assert first == {"type": "queue", "position": 1}
    q.release()  # die is klaar: nu wij
    rest = [json.loads(x) async for x in gen]
    assert [e["type"] for e in rest] == ["start", "delta", "delta", "done"]
    assert q.active == 0 and q.line == []
    # De eigen wachtrij van Ollama is vol (ClusterForge gebruikt dezelfde server): nette fout
    fake.busy = True
    lines = [json.loads(x) async for x in ai.chat(cfg, [], [], "UTC", queue=q)]
    assert lines[-1]["type"] == "error" and lines[-1]["code"] == "busy"
    assert q.active == 0


def test_web_kent_dezelfde_tools():
    """KNOWN_TOOLS in web/src/assistent/tools.ts (met hun woordenboek) = de tools van de server."""
    import re
    from pathlib import Path

    src = (Path(__file__).resolve().parents[2] / "web/src/assistent/tools.ts").read_text()
    block = src.split("export const KNOWN_TOOLS = [", 1)[1].split("]", 1)[0]
    assert sorted(re.findall(r'"([a-z_]+)"', block)) == sorted(t.name for t in TOOLS)


async def test_hartslag_houdt_de_verbinding_open(ollama, monkeypatch):
    """Een proxy (NPM: 60 s) breekt een stille verbinding af: wachten op het eerste woord stuurt
    om de zoveel tijd een regel "wait"."""
    fake, url = ollama
    monkeypatch.setattr(ai, "HEARTBEAT_S", 0.2)
    fake.delay = 0.7
    cfg = ai.Config(url, "", 1, 5, 5, 5, (), False)
    lines = [json.loads(x) async for x in ai.chat(cfg, [], [], "UTC", queue=ai.Queue())]
    kinds = [e["type"] for e in lines]
    assert kinds[0] == "start" and kinds[-1] == "done"
    assert kinds.count("wait") >= 2
    assert "".join(e.get("text", "") for e in lines) == "Hallo Jonas"


async def test_hartslag_stopt_de_bron():
    stopped = asyncio.Event()

    async def bron():
        try:
            yield b"a"
            await asyncio.sleep(10)
            yield b"b"
        finally:
            stopped.set()

    gen = ai.heartbeat(bron(), 0.05)
    assert await gen.__anext__() == b"a"
    assert json.loads(await gen.__anext__()) == {"type": "wait"}
    await gen.aclose()
    await asyncio.wait_for(stopped.wait(), 1)
