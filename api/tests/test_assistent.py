"""AI-assistent (plugin assistent; app/assistent.py, routers/assistent.py, docs/assistent.md).
Een nep-Ollama in hetzelfde proces: /api/ps, /api/tags, /api/show, /api/generate (laden) en een
stromende /api/chat."""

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
from app import assistent_laden as laden
from app.assistent_tools import TOOLS, active, for_model, for_web
from app.main import app
from app.plugins import catalog, runtime
from tests.test_shares import person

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
        # Wat er op de server staat (/api/tags) en het laden (/api/generate)
        self.tags = [
            {"name": "qwen2.5vl:7b", "size": 6_000_000_000},
            {"name": "nomic-embed-text:latest", "size": 274_000_000},
        ]
        self.loads: list[dict] = []
        self.load_delay = 0.0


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
            if self.path == "/api/tags":
                return self._json({"models": fake.tags})
            self._json({"error": "nee"}, 404)

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/show":
                return self._json({"capabilities": fake.caps})
            if self.path == "/api/generate":
                fake.loads.append(body)
                if not any(t["name"] == body["model"] for t in fake.tags):
                    return self._json({"error": f"model '{body['model']}' not found"}, 404)
                time.sleep(fake.load_delay)
                fake.models = [{"name": body["model"], "model": body["model"], "expires_at": ""}]
                return self._json({"model": body["model"], "done": True, "done_reason": "load"})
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
    laden.forget_tags()
    laden.LOADER.current = None
    yield fake, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    ai.forget()
    laden.forget_tags()
    laden.LOADER.current = None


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
    # query en body: parameters van de tool ("x=y" stuurt x als y); pick in de vorm die de
    # web-app kent (tools.ts: shape)
    import re

    pick = re.compile(r"^(\w*)(?:\[([\w,]+)\])?(?::(\d+))?$")
    for t in TOOLS:
        names = {x.name for x in t.params}
        for entry in (*t.query, *t.body):
            assert entry.split("=", 1)[0] in names, (t.name, entry)
        for entry in t.pick:
            assert pick.match(entry), (t.name, entry)
        if t.lookup:
            assert t.write and "{" in t.lookup, t.name
    # Beheer alleen voor een beheerder
    gewoon = {t.name for t in active({"taken", "weer", "camera", "meldingen", "mediabeheer"})}
    beheerder = {t.name for t in active({"taken"}, admin=True)}
    assert "systeemstatus" not in gewoon and {"systeemstatus", "gebruikers"} <= beheerder
    assert "media_overzicht" in gewoon
    assert "media_overzicht" not in {t.name for t in active({"mediabeheer"}, media=False)}
    assert {"taak_maken", "weer_nu", "camera_beeld", "meldingen", "downloads"} <= gewoon
    web = {t["name"]: t for t in for_web(active({"taken"}))}
    assert web["taken_bekijken"]["query"] == ["view", "list_id=list", "q"]
    assert web["taak_afvinken"]["lookup"] == "/api/v1/taken/tasks/{id}"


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
    ctx = {
        "pad": "/map/n1",
        "app": "bestanden",
        "onderdeel": "Bestanden",
        "tabblad": "Mijn bestanden",
        "titel": "Foto's",
        "map_id": "n1",
        "map_naam": "Foto's",
        "selectie": [{"naam": "a.jpg", "id": "n2"}, "b.jpg"],
        "gegevens": "items (2):\n- id=n2 name=a.jpg\n- id=n3 name=b.jpg",
        "tekst": "x" * 15000,
        "onderdelen": ["Bestanden", "Foto's", "Agenda"],
    }
    s = ai.system_prompt("Jonas", ctx, "Europe/Brussels", datetime(2026, 12, 7, 11, 0, tzinfo=UTC))
    assert "Jonas" in s and "maandag 07-12-2026 12:00" in s
    assert "Onderdeel: Bestanden (adres /map/n1), tabblad: Mijn bestanden" in s
    assert "Open map: Foto's (n1)" in s and "Geselecteerd (2): a.jpg (n2), b.jpg" in s
    assert "id=n3 name=b.jpg" in s and "Onderdelen (voor ga_naar): Bestanden, Foto's, Agenda" in s
    assert "huidige_pagina geeft meer" in s  # de tekst paste niet helemaal
    assert len(s) <= 12_000
    # Weinig plaats: de gegevens gaan voor de tekst, de onderdelen vallen als laatste weg
    small = ai.system_prompt("Jonas", ctx, "UTC", room=2600)
    assert len(small) <= 2600 and "id=n3 name=b.jpg" in small and "Onderdelen" in small
    tiny = ai.system_prompt("Jonas", ctx, "UTC", room=1550)
    assert len(tiny) <= 1550 and "Onderdeel: Bestanden" in tiny and "id=n3" not in tiny
    # Een pagina die niet bestaat, en Pagina meesturen uit
    s = ai.system_prompt("Jonas", {"pad": "/bestanden", "bestaat_niet": True, "uit": True}, "UTC")
    assert "Onderdeel: onbekend (adres /bestanden)" in s and "Pagina niet gevonden" in s
    assert "Pagina meesturen staat uit" in s
    # Rommel in de context breekt niets
    s = ai.system_prompt(
        "J", {"selectie": "geen lijst", "onderdelen": {"x": 1}, "titel": {}}, "UTC"
    )
    assert "- Geselecteerd" not in s and "Onderdelen (" not in s and "- Titel" not in s


def test_tools_per_vraag():
    from app.assistent_tools import modules_for, select

    every = active({"agenda"})
    # Altijd: huidige_pagina, ga_naar, kennisbank en zoeken
    kern = select(every, modules_for("", "Hoe laat is het?"))
    assert [t.name for t in kern] == ["huidige_pagina", "ga_naar", "kennisbank", "zoeken"]
    # Het onderdeel dat open staat, en woorden uit de vraag
    assert "map_inhoud" in {t.name for t in select(every, modules_for("bestanden", "wat is dit?"))}
    names = {t.name for t in select(every, modules_for("muziek", "Zet een afspraak morgen om 9u"))}
    assert "agenda_afspraak_maken" in names and "map_inhoud" not in names
    assert "hernoemen" in {t.name for t in select(every, modules_for("", "Hernoem dat BESTAND"))}
    # Wat het model al gebruikte, blijft erbij (ook zonder trefwoord)
    assert "map_inhoud" in {
        t.name for t in select(every, modules_for("", "en de volgende?", {"map_inhoud"}))
    }
    # Wijzigen in Bestanden alleen als de vraag erom vraagt (en dan ook het opzoeken)
    look = {t.name for t in select(every, modules_for("bestanden", "Wat staat hier?"))}
    assert "map_inhoud" in look and "map_maken" not in look
    make = {t.name for t in select(every, modules_for("bestanden", "Maak een map Facturen"))}
    assert {"map_inhoud", "map_maken", "verplaatsen"} <= make
    assert {"bestanden", "bestanden_schrijven"} <= modules_for("", "Gooi die oude kopie weg")
    # "Onthoud dat ...": een notitie maken (in de map Kennisbank)
    assert {"bestanden", "bestanden_schrijven"} <= modules_for("", "Onthoud dat de code 1234 is")
    date = modules_for("", "Zet een afspraak morgen om 9u")
    assert "agenda" in date and "bestanden_schrijven" not in date
    # Geen woorden die toevallig een trefwoord bevatten
    assert modules_for("", "Ik zoek de mapping van de toetsen") == {"kern"}
    # Minder tools = meer plaats voor de pagina
    assert ai.budget(4096, for_model(kern)) > ai.budget(4096, for_model(every))
    assert ai.budget(4096, for_model(kern), think=True) < ai.budget(4096, for_model(kern))


def test_tools_per_onderdeel():
    """Deel 2 (Jonas 8-12): taken, weer, camera's, meldingen, media en beheer, gekozen op het
    onderdeel dat open staat en op woorden uit de vraag."""
    from app.assistent_tools import modules_for

    assert modules_for("taken", "wat moet ik nog doen?") == {"kern", "taken"}
    assert modules_for("vandaag", "en verder?") == {"kern", "agenda", "taken", "weer"}
    assert modules_for("plugins", "staat alles aan?") == {"kern", "beheer"}
    assert modules_for("downloaden", "hoe ver?") >= {"beheer", "media"}
    cases = {
        "Gaat het morgen regenen?": "weer",
        "Hoe koud wordt het vannacht?": "weer",
        "Vink 'melk kopen' af": "taken",
        "Wat staat er op mijn takenlijst?": "taken",
        "Is er iemand aan de voordeur?": "camera",
        "Was er beweging op de oprit?": "camera",
        "Zijn er ergens problemen of storingen?": "meldingen",
        "Welke films zijn er nieuw?": "media",
        "Vraag de serie Dark aan": "media",
        "Hoe ver staat mijn download?": "media",
        "Hoeveel schijfruimte is er nog?": "beheer",
        "Welke plugins staan uit?": "beheer",
    }
    for question, module in cases.items():
        assert module in modules_for("", question), question
    # Een tijdwoord is de agenda, tenzij de vraag over iets anders gaat
    assert "agenda" in modules_for("", "Wat heb ik morgen?")
    assert modules_for("", "Hoe is het weer morgen?") == {"kern", "weer"}
    # Een gewone vraag haalt niet alles binnen
    assert modules_for("", "Kun je eens kijken naar dit vinkje?") == {"kern"}


def test_antwoord_van_een_tool_en_plaats_voor_de_pagina():
    assert ai.result_chars(0) == ai.result_chars(4096) == (4096 - ai.ANSWER_TOKENS) * 3 // 4
    assert ai.result_chars(1000) == ai.MIN_RESULT and ai.result_chars(131072) == ai.MAX_RESULT
    limit = 9000
    first = [{"role": "user", "content": "wat zie je?"}]
    assert ai.system_room(limit, first) > 8000  # de eerste vraag: bijna alles voor de pagina
    long = [{"role": "user", "content": "x" * 2000}, {"role": "assistant", "content": "y" * 9000}]
    long.append({"role": "user", "content": "en nu?"})
    assert ai.system_room(limit, long) == limit - int(limit * 0.4)
    huge = [{"role": "user", "content": "z" * 20000}]
    assert ai.system_room(limit, huge) == 1500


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
    assert sum(ai._cost(m) for m in cut) <= small
    # Alleen het nieuwste tool-antwoord is te lang: dat wordt korter, tot het past
    last = [msgs[0], msgs[-4], msgs[-3], {"role": "tool", "content": "r" * 40000}]
    cut = ai.fit([dict(m) for m in last], small)
    assert cut[3]["content"].endswith("(ingekort)") and sum(ai._cost(m) for m in cut) <= small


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


async def test_alleen_de_tools_die_bij_de_vraag_passen(client, admin, settings, rt, ollama):
    """Elke tool kost plaats in het venster van het model (4096 tokens standaard): het model
    krijgt de kern, de tools van het onderdeel dat open staat en die waar de vraag over gaat."""
    fake, url = ollama
    headers, _ = admin
    await _aan(client, headers, url)
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["result_chars"] == ai.result_chars(0)  # /api/ps zegt geen context_length
    assert {"huidige_pagina", "ga_naar", "map_inhoud"} <= {t["name"] for t in st["tools"]}
    assert next(t for t in st["tools"] if t["name"] == "huidige_pagina")["kind"] == "page"

    async def ask(text, ctx, history=()):
        msgs = [*history, {"role": "user", "content": text}]
        r = await client.post(
            f"{API}/chat", json={"messages": msgs, "context": ctx}, headers=headers
        )
        assert r.status_code == 200, r.text
        return [t["function"]["name"] for t in fake.bodies[-1]["tools"]]

    assert await ask("Wat kan ik hier?", {"app": "tools"}) == [
        "huidige_pagina",
        "ga_naar",
        "kennisbank",
        "zoeken",
    ]
    # Media staat uit in de tests: geen tools van media (ze zouden alleen 503 geven)
    assert await ask("Welke films zijn er?", {"app": "films"}) == [
        "huidige_pagina",
        "ga_naar",
        "kennisbank",
        "zoeken",
    ]
    # Beheer: de beheerder krijgt de tools van beheer (een gewone gebruiker nooit: active())
    assert "systeemstatus" in await ask("Is alles in orde?", {"app": "beheer"})
    assert "map_inhoud" in await ask("Wat zie je?", {"app": "bestanden"})
    assert "hernoemen" in await ask("Hernoem het bestand", {"app": "muziek"})
    used = [
        {"role": "user", "content": "Wat staat er in Foto's?"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "1", "name": "map_inhoud", "arguments": {}}],
        },
        {"role": "tool", "content": "[]", "tool_name": "map_inhoud"},
        {"role": "assistant", "content": "Niets."},
    ]
    assert "map_inhoud" in await ask("En nu?", {"app": "muziek"}, used)
    # De pagina staat in de systeemprompt
    await ask("Wat zie je?", {"app": "bestanden", "onderdeel": "Bestanden", "pad": "/map/n1"})
    system = fake.bodies[-1]["messages"][0]["content"]
    assert "Onderdeel: Bestanden (adres /map/n1)" in system
    # Met een groot venster: een langer antwoord van een tool
    fake.models[0]["context_length"] = 32768
    ai.forget()
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["context"] == 32768 and st["result_chars"] == ai.result_chars(32768) > 8000 - 1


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


# --- model laden (app/assistent_laden.py) -------------------------------------------------------


def test_welk_model_de_knop_laadt():
    base = ai.config({})
    tags = [{"name": "qwen2.5vl:7b", "size": 6_000_000_000}, {"name": "nomic-embed-text:latest"}]
    assert laden.target(base, "", tags) == "qwen2.5vl:7b"  # het enige taalmodel
    assert laden.target(base, "qwen2.5vl:7b", tags) == "qwen2.5vl:7b"
    two = [*tags, {"name": "llama3:8b"}]
    assert laden.target(base, "", two) is None  # twijfel: een beheerder kiest
    assert laden.target(base, "llama3:8b", two) == "llama3:8b"  # het laatst geziene
    assert laden.target(base, "weg:1b", two) is None  # onthouden, maar niet meer op de server
    assert laden.target(base, "x:1b", []) == "x:1b"  # lijst onbekend: het onthouden model
    want = ai.Config(**{**base.__dict__, "model": "qwen3:8b"})
    assert laden.target(want, "llama3:8b", two) == "qwen3:8b"  # het ingestelde wint altijd


def test_laadtijd_schatten_en_keep_alive():
    assert laden.estimate(6_000_000_000, None) == pytest.approx(27.0)  # 3 s + 6 GB aan 250 MB/s
    assert laden.estimate(6_000_000_000, 8.4) == 8.4  # de vorige keer
    assert laden.estimate(0, None) == laden.LOAD_DEFAULT_S
    assert laden.previous({"laadtijd": {"qwen3:latest": 5.0}}, "qwen3") == 5.0
    assert laden.previous({"laadtijd": {"qwen3:latest": "x"}}, "qwen3") is None
    assert ai.keep_alive_option("") is None and ai.keep_alive_option("lang") is None
    assert ai.keep_alive_option("-1") == -1 and ai.keep_alive_option(" 30m ") == "30m"
    state = {"assistent": {"options": {"laden_keep_alive": "24h"}}}
    assert ai.config(state).load_keep_alive == "24h"
    assert ai.config({}).load_keep_alive is None


def test_embedding_model_telt_niet():
    base = ai.config({})
    both = [{"name": "nomic-embed-text:latest"}, {"name": "qwen3:8b"}]
    assert ai.choose(base, both).model == "qwen3:8b"
    with pytest.raises(ai.AssistError) as e:
        ai.choose(base, [{"name": "nomic-embed-text:latest"}])
    assert e.value.code == "other_model"


async def test_model_laden_met_voortgang(client, admin, settings, rt, ollama, monkeypatch):
    fake, url = ollama
    headers, _ = admin
    fake.models = []
    fake.load_delay = 0.3
    monkeypatch.setattr(laden, "PROGRESS_S", 0.05)
    await _aan(client, headers, url)
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["error"]["code"] == "not_loaded" and st["loading"] is None
    # Het enige taalmodel op de server (het embedding-model telt niet), ~27 s voor 6 GB
    assert st["load"] == {
        "model": "qwen2.5vl:7b",
        "expected": 27.0,
        "missing": False,
        "choices": [],
        "until": None,
    }
    r = await client.post(
        f"{API}/chat", json={"messages": [{"role": "user", "content": "x"}]}, headers=headers
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "assistent_not_loaded"

    r = await client.post(f"{API}/load", json={}, headers=headers)
    assert r.status_code == 200, r.text
    ev = _lines(r.text)
    assert ev[0]["type"] == "loading" and ev[0]["model"] == "qwen2.5vl:7b"
    assert ev[0]["expected"] == 27.0 and len(ev) >= 3
    assert ev[-1]["type"] == "loaded" and ev[-1]["seconds"] >= 0.3
    # Alleen het model: geen keep_alive (de standaard van de server), geen options
    assert fake.loads == [{"model": "qwen2.5vl:7b"}]
    await laden.LOADER.current.task  # het onthouden loopt na de laatste regel
    async with laden.maker(settings)() as s:
        mem = await laden.memory(s)
    assert mem["laatst_geladen"] == "qwen2.5vl:7b"
    assert 0.3 <= mem["laadtijd"]["qwen2.5vl:7b"] < 5
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["loaded"] and st["model"] == "qwen2.5vl:7b" and st["load"] is None
    # Staat al geladen: niets naar Ollama
    r = await client.post(f"{API}/load", json={}, headers=headers)
    assert _lines(r.text) == [{"type": "loaded", "model": "qwen2.5vl:7b", "seconds": 0}]
    assert len(fake.loads) == 1
    # De volgende keer schat de balk de echte laadtijd
    fake.models = []
    ai.forget()
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["load"]["expected"] == mem["laadtijd"]["qwen2.5vl:7b"]


async def test_twee_keer_laden_is_een_laadbeurt(client, admin, settings, rt, ollama, monkeypatch):
    fake, url = ollama
    headers, _ = admin
    fake.models = []
    fake.load_delay = 0.3
    monkeypatch.setattr(laden, "PROGRESS_S", 0.05)
    await _aan(client, headers, url)
    a, b = await asyncio.gather(
        client.post(f"{API}/load", json={}, headers=headers),
        client.post(f"{API}/load", json={}, headers=headers),
    )
    assert _lines(a.text)[-1]["type"] == "loaded" and _lines(b.text)[-1]["type"] == "loaded"
    assert len(fake.loads) == 1


async def test_laden_nooit_naast_een_ander_model(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    fake.tags.append({"name": "qwen3:8b", "size": 5_000_000_000})
    await _aan(client, headers, url, model="qwen3:8b")
    r = await client.post(f"{API}/load", json={}, headers=headers)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "assistent_other_model"
    assert fake.loads == []
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["error"]["code"] == "other_model" and st["load"] is None
    # Het ingestelde model staat niet op de server: dat zegt het paneel meteen
    fake.models = []
    ai.forget()
    r = await client.put(
        f"{PLUGINS}/assistent/options",
        json={"values": {"url": url, "model": "bestaat:niet"}},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["load"]["model"] == "bestaat:niet" and st["load"]["missing"]
    r = await client.post(f"{API}/load", json={}, headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "assistent_not_found"
    assert fake.loads == []


async def test_laden_pauze_keuze_en_keep_alive(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    fake.models = []
    fake.tags.append({"name": "llama3:8b", "size": 4_700_000_000})
    await _aan(client, headers, url, pauzevensters="0-60")
    st = (await client.get(f"{API}/status", headers=headers)).json()
    # Twee taalmodellen en niets onthouden: de beheerder kiest
    assert st["load"]["model"] is None and st["load"]["choices"] == ["qwen2.5vl:7b", "llama3:8b"]
    assert st["load"]["until"]  # pauzevenster: de GPU is gereserveerd
    r = await client.post(f"{API}/load", json={"model": "llama3:8b"}, headers=headers)
    assert r.status_code == 503 and r.json()["detail"]["code"] == "assistent_pause"

    values = {"url": url, "pauzevensters": "", "laden_keep_alive": "-1"}
    r = await client.put(f"{PLUGINS}/assistent/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text
    # Een gewone gebruiker kiest niet: geen keuzelijst, en een opgegeven model telt niet
    user, _ = await person(client, headers, "eva@example.nl")
    st = (await client.get(f"{API}/status", headers=user)).json()
    assert st["load"]["model"] is None and st["load"]["choices"] == []
    r = await client.post(f"{API}/load", json={"model": "llama3:8b"}, headers=user)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "assistent_no_target"
    # Een embedding-model of iets dat er niet staat: nee
    for name in ("nomic-embed-text:latest", "bestaat:niet"):
        r = await client.post(f"{API}/load", json={"model": name}, headers=headers)
        assert r.status_code == 404 and r.json()["detail"]["code"] == "assistent_not_found"
    assert fake.loads == []
    # De beheerder kiest; keep_alive zoals ingesteld
    r = await client.post(f"{API}/load", json={"model": "llama3:8b"}, headers=headers)
    assert _lines(r.text)[-1] == {"type": "loaded", "model": "llama3:8b", "seconds": 0.0}
    assert fake.loads == [{"model": "llama3:8b", "keep_alive": -1}]
    # Daarna laadt de knop dat model ook voor een gewone gebruiker
    await laden.LOADER.current.task
    fake.models = []
    ai.forget()
    st = (await client.get(f"{API}/status", headers=user)).json()
    assert st["load"]["model"] == "llama3:8b"


async def test_laden_mislukt(client, admin, settings, rt, ollama):
    fake, url = ollama
    headers, _ = admin
    fake.models = []
    await _aan(client, headers, url)
    # In de (onthouden) lijst van de server, maar Ollama kent het niet (meer): de stroom meldt het
    laden._tags[url] = (time.monotonic(), [*fake.tags, {"name": "weg:1b"}])
    r = await client.post(f"{API}/load", json={"model": "weg:1b"}, headers=headers)
    assert r.status_code == 200
    last = _lines(r.text)[-1]
    assert last["type"] == "error" and last["code"] == "not_found" and last["model"] == "weg:1b"
    assert fake.loads == [{"model": "weg:1b"}]
    await laden.LOADER.current.task
    async with laden.maker(settings)() as s:
        assert "laatst_geladen" not in await laden.memory(s)  # niet onthouden
    st = (await client.get(f"{API}/status", headers=headers)).json()
    assert st["loading"] is None and st["error"]["code"] == "not_loaded"


async def test_vraag_wacht_op_het_laden(client, admin, settings, rt, ollama, monkeypatch):
    fake, url = ollama
    headers, _ = admin
    fake.models = []
    fake.load_delay = 0.3
    monkeypatch.setattr(laden, "PROGRESS_S", 0.05)
    await _aan(client, headers, url, laden_toestaan=True)
    body = {"messages": [{"role": "user", "content": "Hoi"}]}
    r = await client.post(f"{API}/chat", json=body, headers=headers)
    assert r.status_code == 200, r.text
    types = [e["type"] for e in _lines(r.text)]
    assert types[0] == "loading" and types[-4:] == ["start", "delta", "delta", "done"]
    assert fake.loads == [{"model": "qwen2.5vl:7b"}]
    assert fake.bodies[-1]["model"] == "qwen2.5vl:7b" and "options" not in fake.bodies[-1]

    # Laadt het al (de knop), dan volgt een vraag dezelfde laadbeurt, ook zonder laden_toestaan
    await laden.LOADER.current.task
    fake.models = []
    ai.forget()
    values = {"url": url, "laden_toestaan": False}
    r = await client.put(f"{PLUGINS}/assistent/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text

    fake.load_delay = 0.8
    started = asyncio.Event()
    real = laden.LOADER.start

    def start(*a, **k):
        job = real(*a, **k)
        started.set()
        return job

    monkeypatch.setattr(laden.LOADER, "start", start)

    async def ask():
        await started.wait()  # pas als het laden begonnen is
        return await client.post(f"{API}/chat", json=body, headers=headers)

    loading, answer = await asyncio.gather(
        client.post(f"{API}/load", json={}, headers=headers), ask()
    )
    assert _lines(loading.text)[-1]["type"] == "loaded"
    types = [e["type"] for e in _lines(answer.text)]
    assert types[0] == "loading" and types[-1] == "done"
    assert len(fake.loads) == 2


async def test_kennisbank_met_eigen_notities(client, admin, settings, rt, ollama):
    """De tool kennisbank (GET /kennis): de handleiding voor iedereen, de documentatie alleen voor
    een beheerder, en de notities uit de eigen map Kennisbank (met submappen), nooit die van een
    ander, niet uit de prullenbak en geen afbeeldingen of te grote bestanden."""
    from tests.test_files import mkdir, put

    _, url = ollama
    headers, _ = admin
    assert (await client.get(f"{API}/kennis?q=delen", headers=headers)).status_code == 404  # uit
    await _aan(client, headers, url)
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    folder = await mkdir(client, headers, root, "kennisbank")  # hoofdletters tellen niet
    sub = await mkdir(client, headers, folder, "Thuis")
    r = await put(client, headers, sub, "wifi.md", b"# Wifi\n\nDe gastenwifi: zie de koelkast.")
    assert r.status_code == 201, r.text
    note = r.json()["id"]
    await put(client, headers, folder, "foto.png", b"gastenwifi")
    await put(client, headers, folder, "groot.txt", b"gastenwifi " * 20_000)

    r = await client.get(f"{API}/kennis", params={"q": "gastenwifi"}, headers=headers)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    text = r.text
    assert f"[1] Notitie: Wifi (bestand {note})" in text and "koelkast" in text
    assert text.count("Notitie:") == 1  # geen afbeelding, geen te groot bestand
    assert f"Eigen notities: map Kennisbank ({folder}), 1 tekst- of markdownbestand." in text
    assert len(text) <= ai.result_chars(0)
    # De handleiding en de documentatie (beheerder)
    r = await client.get(f"{API}/kennis", params={"q": "map delen link"}, headers=headers)
    assert "Handleiding: Aan de slag" in r.text
    q = {"q": "poorten clusterforge smb publiceren"}
    assert "Documentatie:" in (await client.get(f"{API}/kennis", params=q, headers=headers)).text

    # Een gewone gebruiker: geen documentatie en niet de notities van een ander
    user, _ = await person(client, headers, "eva@example.nl")
    r = await client.get(f"{API}/kennis", params={"q": "gastenwifi"}, headers=user)
    assert r.status_code == 200 and "Notitie" not in r.text and "die is er nog niet" in r.text
    assert "Documentatie:" not in (await client.get(f"{API}/kennis", params=q, headers=user)).text
    guest, _ = await person(client, headers, "gast@example.nl", role="guest")
    r = await client.get(f"{API}/kennis", params={"q": "delen"}, headers=guest)
    assert r.status_code == 403
    r = await client.get(f"{API}/kennis", params={"q": ""}, headers=headers)
    assert r.status_code == 422

    # Een andere map (instelling kennis_map) en de prullenbak
    values = {"url": url, "kennis_map": "Thuis"}
    r = await client.put(f"{PLUGINS}/assistent/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text
    r = await client.get(f"{API}/kennis", params={"q": "gastenwifi"}, headers=headers)
    assert "die is er nog niet" in r.text  # Thuis staat niet in de hoofdmap
    values["kennis_map"] = ""
    r = await client.put(f"{PLUGINS}/assistent/options", json={"values": values}, headers=headers)
    assert (await client.delete(f"/api/v1/files/{sub}", headers=headers)).status_code in (200, 204)
    r = await client.get(f"{API}/kennis", params={"q": "gastenwifi"}, headers=headers)
    assert "Notitie" not in r.text and "nog geen tekst- of markdownbestanden" in r.text
