"""AI-assistent (plugin `assistent`, docs/assistent.md): een chatbot in het platform die meekijkt
en meehelpt, op de lokale Ollama van Jonas (CT 151). Het platform laadt zelf geen model:

- het model is wat Ollama nu geladen heeft (GET /api/ps), of het model uit de instellingen als dat
  geladen is. Staat er een ANDER model geladen, dan weigeren we: nooit een model verdringen.
  Staat er niets geladen, dan laadt de gebruiker het met de knop "Model laden" (hetzelfde model,
  app/assistent_laden.py), of vanzelf bij een vraag als de beheerder dat aanzette
  (`laden_toestaan`). Nooit naast of in plaats van een ander model.
- keep_alive wordt nooit korter: elke aanvraag aan Ollama zet de vervaltijd van het model op haar
  keep_alive (of de standaard van de server). We geven de resterende tijd mee (minstens 5 min), of
  -1 als het model voor altijd geladen is.
- geen `options` die het model opnieuw laden (num_ctx, num_gpu, …).
- de GPU is in tijdsloten verdeeld: één aanvraag tegelijk (instelbaar) in een wachtrij met
  plaats, nette time-outs (wachten, eerste woord, totaal) en optioneel pauzevensters.

De tools (acties via de eigen API) voert de browser uit met de sessie van de gebruiker, na een
bevestiging bij elke schrijfactie (web/src/assistent/). De server stuurt het model alleen de
beschrijving; hij doet zelf niets namens het model. Zo mag de assistent nooit meer dan de
gebruiker zelf.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import logging
import math
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx

from app import plugins

log = logging.getLogger("app.assistent")

PLUGIN = "assistent"
# Geen standaardadres (publieke release, 13/12): leeg = niet ingesteld (Beheer → Plugins)
DEFAULT_URL = ""
PS_TTL_S = 5.0
SHOW_TTL_S = 600.0
MIN_KEEP_S = 300  # zoals de standaard van Ollama: korter dan dit geven we nooit mee
FOREVER_S = 365 * 24 * 3600
MAX_IMAGE_PX = 1280
MAX_IMAGE_BYTES = 40 * 1024 * 1024
# Zolang er niets anders te sturen is (wachtrij, pauze, wachten op het eerste woord): om de zoveel
# seconden een lege regel {"type": "wait"}, zodat een proxy ervoor (Nginx Proxy Manager, standaard
# 60 s) de verbinding niet als dood afbreekt
HEARTBEAT_S = 15.0


class AssistError(Exception):
    """Een fout voor de gebruiker: code (i18n in de web-app) en een Nederlandse tekst."""

    def __init__(self, code: str, message: str, **params: Any):
        super().__init__(message)
        self.code = code
        self.message = message
        self.params = params


# --- instellingen ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Config:
    url: str
    model: str
    slots: int
    wait_s: float
    first_s: float
    total_s: float
    pauses: tuple[tuple[int, int], ...]
    may_load: bool
    think: bool = False
    # keep_alive als de assistent het model zelf laadt (`laden_keep_alive`); None = die van de
    # server (OLLAMA_KEEP_ALIVE), we geven dan niets mee
    load_keep_alive: str | int | None = None


def _num(v: Any, default: float, lo: float, hi: float) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return default
    return min(max(n, lo), hi)


def parse_pauses(text: str) -> tuple[tuple[int, int], ...]:
    """ "20-35, 45-60" → ((20, 35), (45, 60)): minuten van elk uur, begin tot (niet t/m) einde.
    Wat niet klopt, valt weg."""
    out = []
    for part in re.split(r"[,;\s]+", text or ""):
        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", part.strip())
        if not m:
            continue
        a, b = int(m.group(1)), int(m.group(2))
        if 0 <= a < b <= 60:
            out.append((a, b))
    return tuple(out)


KEEP_ALIVE = re.compile(r"^(-1|\d+(\.\d+)?(ms|s|m|h)?)$")


def keep_alive_option(text: str) -> str | int | None:
    """De keep_alive voor het laden uit de instellingen: "30m", "24h", "-1" (altijd), ...
    Leeg of ongeldig = die van de server (None)."""
    s = (text or "").strip()
    if not s or not KEEP_ALIVE.fullmatch(s):
        return None
    return -1 if s == "-1" else s


def clean_url(url: str) -> str:
    url = (url or "").strip().rstrip("/") or DEFAULT_URL
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return ""
    return url


def config(state: dict[str, dict[str, Any]]) -> Config:
    o = plugins.options_of(state, PLUGIN)
    return Config(
        url=clean_url(str(o.get("url") or "")),
        model=str(o.get("model") or "").strip(),
        slots=int(_num(o.get("tegelijk"), 1, 1, 8)),
        wait_s=_num(o.get("wachten_s"), 180, 5, 3600),
        first_s=_num(o.get("eerste_woord_s"), 180, 10, 1800),
        total_s=_num(o.get("totaal_s"), 600, 30, 3600),
        pauses=parse_pauses(str(o.get("pauzevensters") or "")),
        may_load=bool(o.get("laden_toestaan")),
        think=bool(o.get("nadenken")),
        load_keep_alive=keep_alive_option(str(o.get("laden_keep_alive") or "")),
    )


# --- Ollama: wat er geladen is ------------------------------------------------------------------

_ps: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_show: dict[tuple[str, str], tuple[float, list[str]]] = {}


def forget() -> None:
    _ps.clear()
    _show.clear()


def _client(timeout: float = 5.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout, follow_redirects=False)


async def loaded(url: str, *, fresh: bool = False) -> list[dict[str, Any]]:
    """De modellen die Ollama nu in het geheugen heeft (GET /api/ps), 5 s onthouden."""
    hit = _ps.get(url)
    now = time.monotonic()
    if hit and not fresh and now - hit[0] < PS_TTL_S:
        return hit[1]
    try:
        async with _client() as c:
            r = await c.get(url + "/api/ps")
            r.raise_for_status()
            models = r.json().get("models") or []
    except (httpx.HTTPError, ValueError) as e:
        raise AssistError(
            "offline", "De AI-server antwoordt niet. Probeer het straks opnieuw."
        ) from e
    models = [m for m in models if isinstance(m, dict) and (m.get("name") or m.get("model"))]
    _ps[url] = (now, models)
    return models


async def capabilities(url: str, model: str) -> list[str]:
    """Wat het model kan (POST /api/show: completion, vision, tools, thinking). Laadt niets."""
    key = (url, model)
    hit = _show.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < SHOW_TTL_S:
        return hit[1]
    caps: list[str] = []
    try:
        async with _client(10.0) as c:
            r = await c.post(url + "/api/show", json={"model": model})
            if r.status_code == 200:
                caps = [str(x) for x in (r.json().get("capabilities") or [])]
    except (httpx.HTTPError, ValueError):
        return []  # niet onthouden: straks opnieuw vragen
    _show[key] = (now, caps)
    return caps


def _name(m: dict[str, Any]) -> str:
    return str(m.get("name") or m.get("model") or "")


def is_chat_model(name: str) -> bool:
    """Geen embedding-model (nomic-embed-text, mxbai-embed-large, ...): daarmee chat je niet."""
    return "embed" not in name.lower()


def same_model(a: str, b: str) -> bool:
    def norm(x: str) -> str:
        x = x.strip().lower()
        return x if ":" in x else x + ":latest"

    return norm(a) == norm(b)


def parse_expiry(text: str) -> datetime | None:
    """De expires_at van Ollama (Go: nanoseconden en een offset) als datetime."""
    if not text:
        return None
    m = re.fullmatch(
        r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d+))?(Z|[+-]\d\d:\d\d)?", text.strip()
    )
    if not m:
        return None
    frac = (m.group(2) or "0")[:6].ljust(6, "0")
    tz = m.group(3) or "Z"
    tz = "+00:00" if tz == "Z" else tz
    try:
        return datetime.fromisoformat(f"{m.group(1)}.{frac}{tz}")
    except ValueError:
        return None


def keep_alive_for(model: dict[str, Any] | None, now: datetime | None = None) -> int | str:
    """Wat we als keep_alive meegeven: nooit korter dan wat het model nog had. -1 = voor altijd."""
    if model is None:
        return f"{MIN_KEEP_S}s"
    exp = parse_expiry(str(model.get("expires_at") or ""))
    if exp is None:
        return f"{MIN_KEEP_S}s"
    left = (exp - (now or datetime.now(UTC))).total_seconds()
    if left > FOREVER_S:
        return -1
    return f"{max(MIN_KEEP_S, math.ceil(left))}s"


@dataclass
class Choice:
    model: str
    keep_alive: int | str | None  # None: niets meegeven (de standaard van de server)
    loaded: bool
    # Het contextvenster waarmee het model geladen is (GET /api/ps, context_length); 0 = onbekend
    context: int = 0


def _ctx(m: dict[str, Any]) -> int:
    try:
        return max(0, int(m.get("context_length") or 0))
    except (TypeError, ValueError):
        return 0


def choose(cfg: Config, models: list[dict[str, Any]]) -> Choice:
    """Welk model, zonder er ooit een te laten laden dat er niet al is (tenzij toegestaan)."""
    if cfg.model:
        for m in models:
            if same_model(_name(m), cfg.model):
                return Choice(_name(m), keep_alive_for(m), True, _ctx(m))
        if models:
            raise AssistError(
                "other_model",
                f"Op de AI-server staat nu een ander model geladen ({_name(models[0])}). "
                "De assistent laadt geen ander model in; probeer het straks opnieuw of kies dat "
                "model in de instellingen.",
                model=_name(models[0]),
            )
        if cfg.may_load:
            return Choice(cfg.model, cfg.load_keep_alive, False)
        raise AssistError(
            "not_loaded",
            "Het model is nu niet geladen op de AI-server. Laad het met de knop "
            '"Model laden" en probeer het dan opnieuw.',
        )
    if not models:
        raise AssistError(
            "not_loaded",
            "Er is nu geen model geladen op de AI-server. Laad het met de knop "
            '"Model laden" en probeer het dan opnieuw.',
        )
    chat = [m for m in models if is_chat_model(_name(m))]
    if not chat:
        # Alleen een embedding-model geladen (van iets anders): daar chat je niet mee, en
        # ernaast laden doen we niet
        raise AssistError(
            "other_model",
            f"Op de AI-server staat nu een ander model geladen ({_name(models[0])}). "
            "De assistent laadt geen ander model in; probeer het straks opnieuw.",
            model=_name(models[0]),
        )
    return Choice(_name(chat[0]), keep_alive_for(chat[0]), True, _ctx(chat[0]))


# --- wachtrij en pauzevensters ------------------------------------------------------------------


@dataclass
class Queue:
    """Eén lijn voor het hele proces (in het cluster draait de app op één node). Eerst in,
    eerst aan de beurt; `active` is wie nu bij Ollama is."""

    active: int = 0
    line: list[object] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    def _poke(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    def position(self, ticket: object) -> int:
        return self.line.index(ticket) + 1

    def try_enter(self, ticket: object, slots: int) -> bool:
        if self.line and self.line[0] is ticket and self.active < slots:
            self.line.pop(0)
            self.active += 1
            self._poke()
            return True
        return False

    def leave(self, ticket: object) -> None:
        if ticket in self.line:
            self.line.remove(ticket)
            self._poke()

    def release(self) -> None:
        self.active = max(0, self.active - 1)
        self._poke()


QUEUE = Queue()


def pause_until(pauses: tuple[tuple[int, int], ...], now: datetime) -> datetime | None:
    """Valt nu in een pauzevenster: tot wanneer (lokale tijd). Anders None."""
    for a, b in pauses:
        if a <= now.minute < b:
            end = now.replace(minute=0, second=0, microsecond=0) + timedelta(minutes=b)
            return end
    return None


# --- berichten naar Ollama ----------------------------------------------------------------------

SYSTEM = """Je bent de assistent van het eigen cloudplatform van deze gebruiker: bestanden, foto's,
media, agenda en meer. Je helpt live mee met wat de gebruiker nu open heeft. Antwoord kort en
concreet, in de taal van de gebruiker (meestal Nederlands).

Regels:
- Je ziet het scherm niet als beeld. Wat er nu open staat, staat hieronder bij "Pagina": het
  onderdeel, het adres, het tabblad, de selectie, de gegevens die de pagina laadde en de tekst.
  Meer nodig: roep huidige_pagina aan. Verzin niets wat daar niet staat.
- Ids zijn kort (n1, n2, ...). Gebruik alleen ids uit de pagina of uit een tool en verzin er
  nooit een. Tegen de gebruiker gebruik je namen, geen ids.
- Een ander onderdeel openen: ga_naar met een naam uit "Onderdelen". Verzin geen adressen.
- Gegevens van een ander onderdeel (taken, weer, camera's, meldingen, media, beheer) haal je met
  je tools op; daarvoor hoeft die pagina niet open te staan.
- Elke wijziging bevestigt de gebruiker eerst in het scherm: zeg kort wat je doet en roep dan de
  tool aan. Geweigerd: niet opnieuw proberen, tenzij de gebruiker het vraagt.
- Hoe iets werkt of waar iets staat: zoek het op met kennisbank, verzin geen menu's. Lukt
  iets niet met je tools, zeg dat eerlijk en zeg waar de gebruiker het zelf vindt.
"""


DAYS = ("maandag", "dinsdag", "woensdag", "donderdag", "vrijdag", "zaterdag", "zondag")
MAX_SELECTED = 50
MAX_APPS = 150


def _s(ctx: dict[str, Any], key: str, n: int) -> str:
    v = ctx.get(key)
    return _clip(str(v), n) if isinstance(v, str | int | float) and v != "" else ""


def _item(v: Any) -> str:
    """Iets uit de selectie: {naam, id} of een naam."""
    if isinstance(v, dict):
        name = _clip(str(v.get("naam") or ""), 200)
        ref = _clip(str(v.get("id") or ""), 60)
        return f"{name} ({ref})" if name and ref else name or ref
    return _clip(str(v), 200)


def page_lines(ctx: dict[str, Any]) -> list[str]:
    """De vaste regels over de pagina (ctx: web/src/assistent/context.ts): onderdeel, adres,
    tabblad, titel, open map of bestand, venster, selectie en geselecteerde tekst."""
    where = _s(ctx, "onderdeel", 80) or "onbekend"
    first = f"- Onderdeel: {where}"
    if pad := _s(ctx, "pad", 300):
        first += f" (adres {pad})"
    if tab := _s(ctx, "tabblad", 80):
        first += f", tabblad: {tab}"
    lines = [first]
    if ctx.get("bestaat_niet"):
        lines.append('- Deze pagina bestaat niet: de gebruiker ziet "Pagina niet gevonden".')
    if ctx.get("uit"):
        lines.append(
            "- Pagina meesturen staat uit: je ziet alleen het adres. Heb je de pagina nodig, "
            "vraag de gebruiker dan om het aan te zetten in het paneel."
        )
    if titel := _s(ctx, "titel", 200):
        lines.append(f"- Titel: {titel}")
    for key, name_key, label in (
        ("map_id", "map_naam", "Open map"),
        ("bestand_id", "bestand_naam", "Open bestand"),
    ):
        name, ref = _s(ctx, name_key, 200), _s(ctx, key, 60)
        if name or ref:
            lines.append(f"- {label}: " + (f"{name} ({ref})" if name and ref else name or ref))
    if venster := _s(ctx, "venster", 200):
        lines.append(f"- Open venster: {venster}")
    sel = ctx.get("selectie")
    if isinstance(sel, list) and sel:
        names = ", ".join(_item(x) for x in sel[:MAX_SELECTED])
        lines.append(f"- Geselecteerd ({len(sel)}): " + _clip(names, 1500))
    if marked := _s(ctx, "geselecteerde_tekst", 2000):
        lines.append("- Geselecteerde tekst:\n" + marked)
    return lines


def system_prompt(
    user_name: str,
    ctx: dict[str, Any],
    tz: str,
    now: datetime | None = None,
    room: int = 12_000,
) -> str:
    """De regels, wie en wanneer, en de pagina (ctx) in hoogstens `room` tekens. Past niet alles,
    dan worden eerst de tekst en de gegevens van de pagina korter (de gegevens krijgen de meeste
    plaats: daar staan de ids in), en valt daarna de lijst met onderdelen weg."""
    t = (now or datetime.now(UTC)).astimezone(_zone(tz))
    head = [
        SYSTEM,
        f"Gebruiker: {user_name}. Nu: {DAYS[t.weekday()]} {t:%d-%m-%Y %H:%M} ({tz}).",
        "Pagina (nu open):",
        *page_lines(ctx),
    ]
    out = "\n".join(head)
    left = room - len(out)
    apps = ctx.get("onderdelen")
    apps_text = ""
    if isinstance(apps, list) and apps:
        names = ", ".join(_clip(str(a), 60) for a in apps[:MAX_APPS])
        apps_text = "\nOnderdelen (voor ga_naar): " + _clip(names, 1200)
        if left - len(apps_text) < 300:
            apps_text = ""
        else:
            left -= len(apps_text)
    data = str(ctx.get("gegevens") or "").strip()
    text = str(ctx.get("tekst") or "").strip()
    data_head = "\nGegevens die de pagina laadde:\n"
    text_head = "\nTekst op de pagina:\n"
    more = "\n(Niet alles paste: huidige_pagina geeft meer.)"
    left -= len(data_head if data else "") + len(text_head if text else "") + len(more)
    want_data = want_text = 0
    if data and text:
        want_text = min(len(text), max(0, left - min(len(data), int(left * 0.65))))
        want_data = min(len(data), max(0, left - want_text))
    elif data:
        want_data = min(len(data), max(0, left))
    elif text:
        want_text = min(len(text), max(0, left))
    # Een stukje van minder dan 200 tekens zegt niets: dan liever weg
    if want_data >= min(200, len(data)) > 0:
        out += data_head + _clip(data, want_data)
    if want_text >= min(200, len(text)) > 0:
        out += text_head + _clip(text, want_text)
    out += apps_text
    if want_data < len(data) or want_text < len(text):
        out += more
    return out


def _clip(s: str, n: int) -> str:
    s = s.strip()
    return s if len(s) <= n else s[: max(0, n - 1)] + "…"


def to_ollama(
    system: str, messages: list[dict[str, Any]], images: dict[str, str]
) -> list[dict[str, Any]]:
    """De berichten van de web-app → die van Ollama. Afbeeldingen (file_id of data) worden base64
    (images: file_id/data-sleutel → base64 jpeg). Een tool-antwoord met een afbeelding wordt een
    tool-bericht plus een gebruikersbericht met de afbeelding (zo werkt het voor elk model)."""
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        role = m.get("role")
        content = str(m.get("content") or "")
        pics = [images[k] for k in _image_keys(m) if k in images]
        if role == "user":
            msg: dict[str, Any] = {"role": "user", "content": content}
            if pics:
                msg["images"] = pics
            out.append(msg)
        elif role == "assistant":
            msg = {"role": "assistant", "content": content}
            calls = m.get("tool_calls")
            if isinstance(calls, list) and calls:
                msg["tool_calls"] = [
                    {
                        "function": {
                            "name": str(c.get("name")),
                            "arguments": c.get("arguments") or {},
                        }
                    }
                    for c in calls
                    if isinstance(c, dict)
                ]
            out.append(msg)
        elif role == "tool":
            msg = {"role": "tool", "content": content}
            if m.get("tool_name"):
                msg["tool_name"] = str(m["tool_name"])
            out.append(msg)
            if pics:
                out.append(
                    {
                        "role": "user",
                        "content": "(De afbeelding uit de tool hierboven.)",
                        "images": pics,
                    }
                )
    return out


def _image_keys(m: dict[str, Any]) -> list[str]:
    """De sleutels van de afbeeldingen van een bericht (zie to_ollama): `_key` als de router hem
    al zette, anders file:<id> of data:<bericht>:<plek>."""
    keys = []
    for i, img in enumerate(m.get("images") or []):
        if not isinstance(img, dict):
            continue
        if img.get("_key"):
            keys.append(str(img["_key"]))
        elif img.get("file_id"):
            keys.append(f"file:{img['file_id']}")
        elif img.get("data"):
            keys.append(f"data:{id(m)}:{i}")
    return keys


DEFAULT_CTX = 4096  # de standaard van Ollama (minder dan 24 GB VRAM) als /api/ps het niet zegt
ANSWER_TOKENS = 768  # ruimte voor het antwoord
THINK_TOKENS = 1024  # en voor het nadenken, als dat aan staat
CHARS_PER_TOKEN = 3  # voorzichtig voor Nederlands
IMAGE_TOKENS = 1000  # ruwweg wat een afbeelding van 1280 px kost
MIN_RESULT = 1200
MAX_RESULT = 8000


def budget(context: int, tools: list[dict[str, Any]], think: bool = False) -> int:
    """Hoeveel tekens systeemprompt + gesprek mogen kosten. We zetten num_ctx nooit zelf (dat
    laadt het model opnieuw): we passen ons aan het venster aan waarmee het model geladen is.
    Elke tool kost ervan: daarom alleen de tools die bij de vraag passen (assistent_tools.select).
    """
    ctx = context or DEFAULT_CTX
    tools_tokens = len(json.dumps(tools, ensure_ascii=False)) // CHARS_PER_TOKEN if tools else 0
    answer = ANSWER_TOKENS + (THINK_TOKENS if think else 0)
    return max(2000, (ctx - answer - tools_tokens) * CHARS_PER_TOKEN)


def result_chars(context: int) -> int:
    """Hoeveel tekens het antwoord van een tool hoogstens is (de web-app kort het zo in):
    ruwweg een kwart van wat er na het antwoord in het venster past."""
    ctx = context or DEFAULT_CTX
    return max(MIN_RESULT, min(MAX_RESULT, (ctx - ANSWER_TOKENS) * CHARS_PER_TOKEN // 4))


def _cost(m: dict[str, Any]) -> int:
    n = len(str(m.get("content") or "")) + 20
    n += (
        len(json.dumps(m.get("tool_calls") or [], ensure_ascii=False)) if m.get("tool_calls") else 0
    )
    return n + len(m.get("images") or []) * IMAGE_TOKENS * CHARS_PER_TOKEN


def _last_user(msgs: list[dict[str, Any]]) -> int:
    return max((i for i, m in enumerate(msgs) if m.get("role") == "user"), default=0)


def system_room(limit: int, history: list[dict[str, Any]]) -> int:
    """Hoeveel tekens de systeemprompt (met de pagina) mag kosten; de rest is voor het gesprek
    (history: zonder systeemprompt). De laatste vraag met haar tool-rondes moet erin; ouder
    gesprek krijgt tot 40 %. Bij de eerste vraag krijgt de pagina dus bijna alles."""
    last = _last_user(history)
    must = sum(_cost(m) for m in history[last:])
    total = sum(_cost(m) for m in history)
    keep = min(total, max(int(limit * 0.4), must))
    return max(1500, limit - keep)


CUT = "… (ingekort)"


def _shrink(m: dict[str, Any], n: int) -> int:
    """Een tool-antwoord inkorten tot hoogstens n tekens; geeft hoeveel tekens dat scheelt."""
    text = str(m.get("content") or "")
    if len(text) <= n:
        return 0
    m["content"] = text[: max(0, n - len(CUT))] + CUT
    return len(text) - len(m["content"])


def fit(messages: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """Laat de oudste berichten weg tot alles in het contextvenster past. De systeemprompt en de
    laatste vraag blijven altijd; een gesprek begint nooit met een los tool-antwoord. Past het
    dan nog niet, dan worden de tool-antwoorden korter: eerst de oudere, de nieuwste het laatst."""
    if not messages:
        return messages
    system, rest = messages[0], list(messages[1:])
    # De laatste vraag van de gebruiker (en wat erna kwam: tool-rondes) blijft altijd
    last_user = _last_user(rest)
    total = _cost(system) + sum(_cost(m) for m in rest)
    start = 0
    while total > limit and start < last_user:
        total -= _cost(rest[start])
        start += 1
    while start < last_user and rest[start].get("role") != "user":
        total -= _cost(rest[start])
        start += 1
    kept = rest[start:]
    tools = [m for m in kept if m.get("role") == "tool"]
    for floor in (1500, 600):
        for m in tools[:-1]:
            if total <= limit:
                break
            total -= _shrink(m, floor)
    if total > limit and tools:
        newest = tools[-1]
        total -= _shrink(newest, max(800, len(str(newest.get("content") or "")) - (total - limit)))
    return [system, *kept]


def jpeg(raw: bytes) -> str:
    """Elk beeld dat Pillow kent → JPEG van hoogstens MAX_IMAGE_PX, base64."""
    from PIL import Image, ImageOps

    try:
        import pillow_heif  # type: ignore[import-untyped]

        pillow_heif.register_heif_opener()
    except Exception:  # noqa: BLE001
        pass
    with Image.open(io.BytesIO(raw)) as im:
        im = ImageOps.exif_transpose(im)
        im.thumbnail((MAX_IMAGE_PX, MAX_IMAGE_PX))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def data_image(data: str) -> str:
    """Een afbeelding uit de browser (base64 of data-URL) → base64 jpeg, gecontroleerd."""
    if data.startswith("data:"):
        data = data.split(",", 1)[-1]
    try:
        raw = base64.b64decode(data, validate=False)
    except ValueError as e:
        raise AssistError("image", "Deze afbeelding kan ik niet lezen.") from e
    if len(raw) > MAX_IMAGE_BYTES:
        raise AssistError("image", "Deze afbeelding is te groot.")
    try:
        return jpeg(raw)
    except Exception as e:  # noqa: BLE001
        raise AssistError("image", "Deze afbeelding kan ik niet lezen.") from e


# --- het gesprek zelf ---------------------------------------------------------------------------


def _event(kind: str, **data: Any) -> bytes:
    return (json.dumps({"type": kind, **data}, ensure_ascii=False) + "\n").encode()


async def chat(
    cfg: Config,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    tz: str,
    queue: Queue = QUEUE,
    think: bool | None = None,
    before: AsyncIterator[bytes] | None = None,
) -> AsyncIterator[bytes]:
    """Het antwoord als NDJSON-regels: loading {model, elapsed, expected}, queue {position},
    pause {until}, wait (hartslag), start {model}, thinking, delta {text}, tool_calls {calls},
    done {}, error {code, message}. `before`: eerst die regels (het model dat nog laadt,
    app/assistent_laden.follow); een AssistError daaruit wordt een error-regel."""
    ticket = object()
    entered = False
    try:
        # 0. het model dat nog laadt (telt niet mee voor de wachttijd in de rij)
        if before is not None:
            async for line in before:
                yield line
        deadline = time.monotonic() + cfg.wait_s
        # 1. pauzevenster (lokale tijd)
        zone = _zone(tz)
        until = pause_until(cfg.pauses, datetime.now(zone))
        if until is not None:
            wait = (until - datetime.now(zone)).total_seconds()
            if time.monotonic() + wait > deadline:
                raise AssistError(
                    "pause",
                    f"De GPU is tot {until:%H:%M} voor iets anders gereserveerd. "
                    "Probeer het daarna opnieuw.",
                    until=f"{until:%H:%M}",
                )
            yield _event("pause", until=f"{until:%H:%M}")
            pause_end = time.monotonic() + max(0.0, wait)
            while (left := pause_end - time.monotonic()) > 0:
                await asyncio.sleep(min(left, HEARTBEAT_S))
                if pause_end - time.monotonic() > 0:
                    yield _event("wait")
        # 2. de wachtrij
        queue.line.append(ticket)
        last = -1
        beat = time.monotonic()
        while not queue.try_enter(ticket, cfg.slots):
            pos = queue.position(ticket)
            if pos != last:
                last = pos
                beat = time.monotonic()
                yield _event("queue", position=pos)
            elif time.monotonic() - beat >= HEARTBEAT_S:
                beat = time.monotonic()
                yield _event("wait")
            left = deadline - time.monotonic()
            if left <= 0:
                raise AssistError(
                    "busy",
                    "Het is nu te druk bij de AI-server. Probeer het zo meteen opnieuw.",
                )
            changed = queue.changed
            try:
                await asyncio.wait_for(changed.wait(), timeout=min(left, 5.0))
            except TimeoutError:
                pass
        entered = True
        # 3. het model (pas nu: intussen kan het veranderd zijn)
        choice = choose(cfg, await loaded(cfg.url, fresh=True))
        yield _event("start", model=choice.model)
        body: dict[str, Any] = {"model": choice.model, "messages": messages, "stream": True}
        if choice.keep_alive is not None:
            body["keep_alive"] = choice.keep_alive
        if tools:
            body["tools"] = tools
        if think is not None:
            body["think"] = think
        async for line in heartbeat(_stream(cfg, body), HEARTBEAT_S):
            yield line
    except AssistError as e:
        yield _event("error", code=e.code, message=e.message, **e.params)
    except Exception:  # noqa: BLE001
        log.exception("Assistent: onverwachte fout")
        yield _event("error", code="server", message="Er ging iets mis. Probeer het opnieuw.")
    finally:
        if entered:
            queue.release()
        else:
            queue.leave(ticket)


async def heartbeat(source: AsyncIterator[bytes], every: float) -> AsyncIterator[bytes]:
    """De regels van source, met {"type": "wait"} als er `every` seconden niets kwam. source
    loopt in één eigen taak (de stroom van httpx mag niet tussen taken wisselen); stopt de
    lezer, dan stopt die taak ook (en daarmee de aanvraag bij Ollama)."""
    q: asyncio.Queue[tuple[int, Any]] = asyncio.Queue()

    async def pump() -> None:
        try:
            async for item in source:
                await q.put((0, item))
            await q.put((1, None))
        except asyncio.CancelledError:
            raise
        except BaseException as e:  # noqa: BLE001 - doorgeven aan de lezer
            await q.put((2, e))

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                kind, value = await asyncio.wait_for(q.get(), timeout=every)
            except TimeoutError:
                yield _event("wait")
                continue
            if kind == 0:
                yield value
            elif kind == 1:
                return
            else:
                raise value
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


def _zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        return ZoneInfo("Europe/Brussels")


async def _stream(cfg: Config, body: dict[str, Any]) -> AsyncIterator[bytes]:
    timeout = httpx.Timeout(connect=5.0, read=cfg.first_s, write=30.0, pool=5.0)
    end = time.monotonic() + cfg.total_s
    calls: list[dict[str, Any]] = []
    thinking = False
    try:
        async with httpx.AsyncClient(timeout=timeout) as c:
            async with c.stream("POST", cfg.url + "/api/chat", json=body) as r:
                if r.status_code != 200:
                    text = (await r.aread()).decode(errors="replace")[:300]
                    log.warning("Ollama gaf %s: %s", r.status_code, text)
                    if r.status_code == 503:
                        # De wachtrij van Ollama zelf is vol (ook ClusterForge gebruikt hem)
                        raise AssistError(
                            "busy",
                            "Het is nu te druk bij de AI-server. Probeer het zo meteen opnieuw.",
                        )
                    raise AssistError("server", "De AI-server gaf een fout. Probeer het opnieuw.")
                async for line in r.aiter_lines():
                    if time.monotonic() > end:
                        raise AssistError(
                            "timeout", "Het antwoord duurde te lang en is afgebroken."
                        )
                    if not line.strip():
                        continue
                    try:
                        part = json.loads(line)
                    except ValueError:
                        continue
                    if part.get("error"):
                        log.warning("Ollama: %s", part["error"])
                        raise AssistError(
                            "server", "De AI-server gaf een fout. Probeer het opnieuw."
                        )
                    msg = part.get("message") or {}
                    if msg.get("thinking") and not thinking:
                        thinking = True
                        yield _event("thinking")
                    if msg.get("content"):
                        yield _event("delta", text=msg["content"])
                    for call in msg.get("tool_calls") or []:
                        fn = (call or {}).get("function") or {}
                        if fn.get("name"):
                            args = fn.get("arguments")
                            if isinstance(args, str):
                                try:
                                    args = json.loads(args)
                                except ValueError:
                                    args = {}
                            calls.append(
                                {
                                    "id": uuid.uuid4().hex[:12],
                                    "name": str(fn["name"]),
                                    "arguments": args if isinstance(args, dict) else {},
                                }
                            )
                    if part.get("done"):
                        break
    except httpx.TimeoutException as e:
        raise AssistError(
            "timeout",
            "De AI-server antwoordt nu niet op tijd (de GPU is misschien bezig). Probeer het "
            "straks opnieuw.",
        ) from e
    except httpx.HTTPError as e:
        raise AssistError(
            "offline", "De AI-server antwoordt niet. Probeer het straks opnieuw."
        ) from e
    if calls:
        yield _event("tool_calls", calls=calls)
    yield _event("done")
