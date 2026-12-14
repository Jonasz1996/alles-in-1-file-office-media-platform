"""Het model laden op vraag van de gebruiker (plugin `assistent`, docs/assistent.md, "Model laden").

Jonas (7-12): "een knop om het model te laden als dat niet het geval is en een balk met
vooruitgang als dat kan". Afspraken:

- Alleen als Ollama NIETS geladen heeft: nooit een model naast of in plaats van een ander. Welk
  model: het ingestelde, anders het model dat de assistent het laatst geladen zag (onthouden in
  setting "assistent"), anders het enige taalmodel op de server (`/api/tags`, zonder
  embedding-modellen). Alleen als dat niets oplevert, kiest een beheerder uit wat er op de
  server staat.
- Niet in een pauzevenster: dan is de GPU voor iets anders gereserveerd.
- Laden = `POST /api/generate` met alleen het model (Ollama laadt het en antwoordt met
  done_reason "load"). keep_alive: wat de beheerder instelde (`laden_keep_alive`), anders de
  standaard van de server zelf (we geven dan niets mee).
- Ollama meldt geen voortgang bij het laden. De balk is een **schatting**: de vorige laadtijd van
  dat model (onthouden), anders de grootte van het model gedeeld door een voorzichtige snelheid.
  Na het laden onthouden we de echte tijd, zodat de volgende balk beter klopt.
- Eén laadbeurt tegelijk voor het hele proces; wie intussen ook laadt of een vraag stelt, volgt
  dezelfde beurt. Het laden loopt op de achtergrond: het paneel sluiten breekt het niet af.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.assistent import (
    AssistError,
    Config,
    _event,
    _name,
    _zone,
    forget,
    is_chat_model,
    loaded,
    pause_until,
    same_model,
)
from app.config import Settings
from app.db import get_engine
from app.models import Setting

log = logging.getLogger("app.assistent")

MEMORY_KEY = "assistent"  # setting: {"laatst_geladen": "...", "laadtijd": {"model": seconden}}
LOAD_MB_S = 250.0  # voorzichtige doorvoer (MB/s) van schijf naar GPU, als we nog niets weten
LOAD_BASE_S = 3.0  # het opstarten van de runner
LOAD_DEFAULT_S = 20.0  # grootte onbekend
PROGRESS_S = 1.0  # om de hoeveel seconden een regel `loading`
TAGS_TTL_S = 30.0

Done = Callable[["Load"], Awaitable[None]]

_tags: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def forget_tags() -> None:
    _tags.clear()


async def installed(url: str) -> list[dict[str, Any]]:
    """De modellen op de server (`GET /api/tags`: naam en grootte), 30 s onthouden. Laadt niets."""
    hit = _tags.get(url)
    now = time.monotonic()
    if hit and now - hit[0] < TAGS_TTL_S:
        return hit[1]
    try:
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as c:
            r = await c.get(url + "/api/tags")
            r.raise_for_status()
            raw = r.json().get("models") or []
    except (httpx.HTTPError, ValueError) as e:
        raise AssistError(
            "offline", "De AI-server antwoordt niet. Probeer het straks opnieuw."
        ) from e
    models = [m for m in raw if isinstance(m, dict) and _name(m)]
    _tags[url] = (now, models)
    return models


def target(cfg: Config, remembered: str, models: list[dict[str, Any]]) -> str | None:
    """Welk model de knop laadt: het ingestelde, het laatst geziene (als het er nog staat), of
    het enige taalmodel op de server. None: een beheerder moet kiezen."""
    if cfg.model:
        return cfg.model
    names = [_name(m) for m in models]
    if remembered and (not names or any(same_model(n, remembered) for n in names)):
        return remembered
    chat = [n for n in names if is_chat_model(n)]
    return chat[0] if len(chat) == 1 else None


def size_of(model: str, models: list[dict[str, Any]]) -> int:
    for m in models:
        if same_model(_name(m), model):
            try:
                return max(0, int(m.get("size") or 0))
            except (TypeError, ValueError):
                return 0
    return 0


def previous(mem: dict[str, Any], model: str) -> float | None:
    """De laadtijd van de vorige keer (s), als we die kennen."""
    times = mem.get("laadtijd")
    if not isinstance(times, dict):
        return None
    for name, seconds in times.items():
        if same_model(str(name), model) and isinstance(seconds, int | float) and seconds > 0:
            return float(seconds)
    return None


def estimate(size: int, before: float | None) -> float:
    """Hoe lang laden ongeveer duurt (s): de vorige keer, anders uit de grootte."""
    if before and before > 0:
        return float(before)
    if size > 0:
        return LOAD_BASE_S + size / (LOAD_MB_S * 1_000_000)
    return LOAD_DEFAULT_S


# --- onthouden (setting "assistent") ------------------------------------------------------------


async def memory(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, MEMORY_KEY, populate_existing=True)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def remember(session: AsyncSession, **changes: Any) -> None:
    """Bijwerken (laadtijd per model wordt aangevuld, niet vervangen)."""
    row = await session.get(Setting, MEMORY_KEY, populate_existing=True)
    value = dict(row.value) if row is not None and isinstance(row.value, dict) else {}
    if "laadtijd" in changes:
        times = dict(value.get("laadtijd") or {})
        times.update(changes.pop("laadtijd"))
        value["laadtijd"] = times
    value.update(changes)
    if row is None:
        session.add(Setting(key=MEMORY_KEY, value=value))
    else:
        row.value = value
    await session.commit()


def maker(settings: Settings) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(settings), expire_on_commit=False)


async def remember_model(settings: Settings, model: str) -> None:
    """Het model dat de assistent geladen zag: dat laadt de knop de volgende keer."""
    try:
        async with maker(settings)() as session:
            await remember(session, laatst_geladen=model)
    except Exception:  # noqa: BLE001 - alleen een geheugensteun
        log.warning("Assistent: model niet onthouden", exc_info=True)


def saver(settings: Settings) -> Done:
    """Na een geslaagde laadbeurt: het model en de echte laadtijd onthouden."""

    async def save(load: Load) -> None:
        async with maker(settings)() as session:
            await remember(
                session,
                laatst_geladen=load.model,
                laadtijd={load.model: round(load.seconds or 0.0, 1)},
            )

    return save


# --- één laadbeurt ------------------------------------------------------------------------------


@dataclass
class Load:
    model: str
    expected: float
    started: float = field(default_factory=time.monotonic)
    done: asyncio.Event = field(default_factory=asyncio.Event)
    error: AssistError | None = None
    seconds: float | None = None
    task: asyncio.Task[None] | None = None

    def elapsed(self) -> float:
        if self.seconds is not None:
            return self.seconds
        return max(0.0, time.monotonic() - self.started)

    def info(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "elapsed": round(self.elapsed(), 1),
            "expected": round(self.expected, 1),
        }


class Loader:
    """Hoogstens één laadbeurt tegelijk; de taak loopt door als niemand meer kijkt."""

    def __init__(self) -> None:
        self.current: Load | None = None

    def busy(self) -> Load | None:
        c = self.current
        return c if c is not None and not c.done.is_set() else None

    def start(
        self,
        cfg: Config,
        model: str,
        expected: float,
        on_done: Done | None = None,
    ) -> Load:
        running = self.busy()
        if running is not None:
            return running
        load = Load(model=model, expected=expected)
        self.current = load
        load.task = asyncio.create_task(self._run(cfg, load, on_done))
        return load

    async def _run(self, cfg: Config, load: Load, on_done: Done | None) -> None:
        try:
            await pull_into_memory(cfg, load.model, load.expected)
            load.seconds = time.monotonic() - load.started
            log.info("Assistent: model %s geladen in %.1f s", load.model, load.seconds)
        except AssistError as e:
            load.error = e
        except Exception:  # noqa: BLE001
            log.exception("Assistent: laden mislukt")
            load.error = AssistError("load", "Het model laden lukte niet. Probeer het opnieuw.")
        finally:
            forget()  # /api/ps en /api/show opnieuw vragen
            load.done.set()
        if on_done is not None and load.error is None:
            try:
                await on_done(load)
            except Exception:  # noqa: BLE001
                log.warning("Assistent: laadtijd niet onthouden", exc_info=True)


LOADER = Loader()


async def pull_into_memory(cfg: Config, model: str, expected: float) -> None:
    """Laat Ollama het model laden: `POST /api/generate` met alleen het model (en keep_alive als
    de beheerder die instelde). Geen `options`: die zouden het model anders laden."""
    body: dict[str, Any] = {"model": model}
    if cfg.load_keep_alive is not None:
        body["keep_alive"] = cfg.load_keep_alive
    timeout = httpx.Timeout(connect=5.0, read=max(180.0, expected * 6), write=30.0, pool=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as c:
            r = await c.post(cfg.url + "/api/generate", json=body)
    except httpx.TimeoutException as e:
        raise AssistError(
            "load",
            "Het laden duurde te lang. Misschien is de AI-server met iets anders bezig; "
            "probeer het straks opnieuw.",
        ) from e
    except httpx.HTTPError as e:
        raise AssistError(
            "offline", "De AI-server antwoordt niet. Probeer het straks opnieuw."
        ) from e
    if r.status_code == 404:
        raise AssistError(
            "not_found", f"Het model {model} staat niet op de AI-server.", model=model
        )
    if r.status_code == 503:
        raise AssistError(
            "busy", "Het is nu te druk bij de AI-server. Probeer het zo meteen opnieuw."
        )
    if r.status_code != 200:
        log.warning("Ollama gaf %s bij laden: %s", r.status_code, r.text[:300])
        raise AssistError("load", "Het model laden lukte niet. Probeer het opnieuw.")


async def follow(load: Load, *, final: bool) -> AsyncIterator[bytes]:
    """De voortgang van een laadbeurt: elke seconde een regel `loading`. Met final ook de afloop
    (`loaded` of `error`); zonder final is de afloop stil, of de AssistError van het laden."""
    while not load.done.is_set():
        yield _event("loading", **load.info())
        try:
            await asyncio.wait_for(load.done.wait(), timeout=PROGRESS_S)
        except TimeoutError:
            pass
    if load.error is not None:
        if not final:
            raise load.error
        e = load.error
        yield _event("error", code=e.code, message=e.message, **e.params)
    elif final:
        yield _event("loaded", model=load.model, seconds=round(load.seconds or 0.0, 1))


# --- wat het paneel aanbiedt, en beginnen ---------------------------------------------------------


def _paused(cfg: Config, tz: str) -> str | None:
    until = pause_until(cfg.pauses, datetime.now(_zone(tz)))
    return f"{until:%H:%M}" if until is not None else None


async def offer(cfg: Config, mem: dict[str, Any], *, admin: bool, tz: str) -> dict[str, Any]:
    """Voor het paneel als er niets geladen is: welk model de knop laadt (of de keuze voor een
    beheerder), hoe lang dat ongeveer duurt, en of de GPU nu gereserveerd is."""
    try:
        models = await installed(cfg.url)
    except AssistError:
        models = []
    name = target(cfg, str(mem.get("laatst_geladen") or ""), models)
    names = [_name(m) for m in models]
    out: dict[str, Any] = {
        "model": name,
        "expected": None,
        "missing": False,
        "choices": [],
        "until": _paused(cfg, tz),
    }
    if name:
        out["expected"] = round(estimate(size_of(name, models), previous(mem, name)), 1)
        out["missing"] = bool(names) and not any(same_model(n, name) for n in names)
    elif admin:
        out["choices"] = [n for n in names if is_chat_model(n)]
    return out


async def begin(
    cfg: Config,
    mem: dict[str, Any],
    *,
    tz: str,
    wanted: str | None = None,
    on_done: Done | None = None,
) -> Load | None:
    """Begin met laden (of volg wie al laadt). None: het model staat al geladen. `wanted`: de
    keuze van een beheerder, alleen als er geen model is ingesteld."""
    running = LOADER.busy()
    if running is not None:
        return running
    until = _paused(cfg, tz)
    if until is not None:
        raise AssistError(
            "pause",
            f"De GPU is tot {until} voor iets anders gereserveerd. Probeer het daarna opnieuw.",
            until=until,
        )
    models = await installed(cfg.url)
    names = [_name(m) for m in models]
    if wanted and not cfg.model:
        found = next((n for n in names if same_model(n, wanted)), None)
        if found is None or not is_chat_model(found):
            raise AssistError(
                "not_found", f"Het model {wanted} staat niet op de AI-server.", model=wanted
            )
        name: str | None = found
    else:
        name = target(cfg, str(mem.get("laatst_geladen") or ""), models)
    if not name:
        raise AssistError(
            "no_target",
            "Er is nog geen model gekozen. Een beheerder kiest het in Beheer → Plugins → "
            "AI-assistent, of laadt het hier één keer.",
        )
    if names and not any(same_model(n, name) for n in names):
        raise AssistError("not_found", f"Het model {name} staat niet op de AI-server.", model=name)
    # Vlak voor het laden nog eens kijken: nooit naast of in plaats van een ander model
    now = await loaded(cfg.url, fresh=True)
    if now:
        if any(same_model(_name(m), name) for m in now):
            return None
        raise AssistError(
            "other_model",
            f"Op de AI-server staat nu een ander model geladen ({_name(now[0])}). "
            "De assistent laadt geen ander model in; probeer het straks opnieuw.",
            model=_name(now[0]),
        )
    expected = estimate(size_of(name, models), previous(mem, name))
    log.info("Assistent: model %s laden (geschat %.0f s)", name, expected)
    return LOADER.start(cfg, name, expected, on_done)
