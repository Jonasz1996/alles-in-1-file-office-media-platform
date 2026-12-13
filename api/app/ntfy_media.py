"""Meldingen naar de centrale ntfy (plugin `ntfy-media`, docs/ntfy-media.md).

Volgens de handleiding van 8/12/2026 ("ntfy-integratie voor alle projecten"): de ntfy-server van
het Mailrelay-cluster (ClusterForge), één topic voor het hele platform (`media`), een eigen
token per app dat alleen mag schrijven. ClusterForge zet NTFY_URL, NTFY_TOKEN en NTFY_TOPIC in
de omgeving; in Beheer → Plugins kan je ze overschrijven. Geen URL of token = uit (de haak geeft
dan None en kost niets).

Alleen meldingen over het platform zelf, nooit iets persoonlijks (meldingen staan 72 uur in de
cache van ntfy en gaan via de gsm):

- disk: een datadisk is bijna vol (high), per node;
- backup: een reservekopie mislukte (high); gelukt alleen als ze eerder mislukte ("opgelost");
- insight: een drempel van Inzichten (high), en "weer normaal" (default) als hij eerder afging;
- virus: de virusscan vond iets (high), zonder bestandsnaam;
- camera_offline: een camera of de camera-opnemer is al 5 minuten onbereikbaar (high), en "weer
  bereikbaar" (default) als dat eerder gemeld is (bugfixronde 8/12 punt 11);
- media_damaged: bestanden missen stukken in de opslag (high, zonder namen), en "opgelost" als
  er geen meer zijn (bugfixronde 1 van 8/12, app/media/integrity.py);
- update: het platform draait een nieuwe commit (info), één keer per commit.

Centraal meldingsysteem (Jonas 8/12, docs/meldingen.md): elke melding met een sleutel krijgt een
vaste probleem-ID (ntfy sequence_id `media-<sleutel>`), een "opgelost" gaat met dezelfde ID, tag
`opgelost` en prioriteit 1, en altijd (ook onder de minimale prioriteit). Vaste prioriteiten:
5 = dienst plat/dataverlies, 4 = verstoord/back-up mislukt (back-up, camera, virus, disk),
3 = waarschuwing (drempel van Inzichten), 2 = info (update; standaard niet gestuurd, dat meldt
ClusterForge), 1 = gelukt/ruis.

Geen ruis: hetzelfde probleem hoogstens één keer per uur (DEDUP_S). Wat niet aankwam (ntfy plat)
gaat in een kleine wachtrij en de taak probeert het elke minuut opnieuw; nooit faalt er een
verzoek of taak op een melding (timeout 5 s).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings

log = logging.getLogger("platform.ntfy_media")

PLUGIN = "ntfy-media"
# Geen standaardadres (publieke release, 13/12): plugin-optie of NTFY_URL, anders uit
DEFAULT_URL = ""
DEFAULT_TOPIC = "media"
TIMEOUT_S = 5.0
DEDUP_S = 3600.0
RETRY_S = 60.0
QUEUE_MAX = 20
STATE_KEY = "ntfy_media"  # setting: {"firing": [sleutels], "commit": "..."}


@dataclass
class Message:
    title: str
    body: str
    priority: int = 3
    tags: list[str] = field(default_factory=list)
    link: str = "/beheer"
    key: str = ""  # om te ontdubbelen; leeg = altijd sturen
    # Ontdubbelen op iets anders dan de probleem-ID (weer: de ID + de kleur, zodat een
    # kleurwissel binnen het uur toch als update gaat); leeg = key
    dedup: str = ""


@dataclass(frozen=True)
class Config:
    url: str
    token: str
    topic: str
    min_priority: int
    base: str  # het adres van het platform, voor de Click-link

    @property
    def on(self) -> bool:
        return bool(self.url and self.token)

    @property
    def source(self) -> str:
        return "env" if os.environ.get("NTFY_TOKEN") else "plugin"


def config(state: dict[str, dict[str, Any]]) -> Config:
    """Plugin-instellingen gaan voor; leeg = de omgeving (ClusterForge). NTFY_URL valt terug op
    het VIP van het Mailrelay-cluster, maar zonder token staat het uit."""
    from app import plugins

    opts = plugins.options_of(state, PLUGIN)

    def pick(key: str, env: str, default: str = "") -> str:
        return str(opts.get(key) or "").strip() or os.environ.get(env, "").strip() or default

    try:
        level = int(opts.get("min_priority") or 3)
    except (TypeError, ValueError):
        level = 3
    return Config(
        url=pick("url", "NTFY_URL", DEFAULT_URL).rstrip("/"),
        token=pick("token", "NTFY_TOKEN"),
        topic=pick("topic", "NTFY_TOPIC", DEFAULT_TOPIC),
        min_priority=min(5, max(1, level)),
        base=pick("platform_url", "PLATFORM_PUBLIC_URL").rstrip("/"),
    )


# --- van een melding (app/notify.py) naar een bericht ---


def message_of(kind: str, params: dict[str, Any], link: str | None) -> Message | None:
    """Het bericht voor deze melding, of None (persoonlijk of niet voor de beheerder)."""
    if kind == "disk":
        node = str(params.get("node") or "")
        return Message(
            "Media: datadisk bijna vol",
            f"De datadisk van {node or 'een node'} staat op {params.get('percent', '?')} %. "
            "Opruimen of extra schijf nodig.",
            4,
            ["warning", "floppy_disk"],
            link or "/beheer/opslag",
            f"disk:{node}",
        )
    if kind == "backup":
        if params.get("state") == "failed":
            return Message(
                "Media: reservekopie mislukt",
                "De reservekopie van het platform is mislukt. Bekijk Beheer → Opslag.",
                4,
                ["warning", "package"],
                link or "/beheer/opslag",
                "backup",
            )
        return Message(
            "Media: reservekopie weer gelukt",
            "De reservekopie is weer gelukt.",
            3,
            ["white_check_mark", "package"],
            "/beheer/opslag",
            "backup",
        )
    if kind == "insight":
        name = str(params.get("name") or "drempel")
        node = str(params.get("node") or "")
        where = f" op {node}" if node else ""
        value = str(params.get("value") or "")
        key = f"insight:{name}:{node}"
        if params.get("state") == "resolved":
            return Message(
                f"Media: {name} weer normaal",
                f"{name}{where} is weer normaal ({value}).",
                3,
                ["white_check_mark"],
                link or "/inzichten",
                key,
            )
        return Message(
            f"Media: {name}",
            f"Drempel overschreden: {name}{where} ({value}).",
            3,
            ["warning", "chart_with_upwards_trend"],
            link or "/inzichten",
            key,
        )
    if kind == "camera_offline":
        recorder = bool(params.get("recorder"))
        what = "de camera-opnemer" if recorder else f"camera {params.get('camera') or '?'}"
        key = "camera:" + ("opnemer" if recorder else str(params.get("id") or params.get("camera")))
        if params.get("state") == "resolved":
            return Message(
                f"Media: {what} weer bereikbaar",
                f"{what[0].upper()}{what[1:]} is weer bereikbaar.",
                3,
                ["white_check_mark", "video_camera"],
                link or "/camera",
                key,
            )
        since = str(params.get("since") or "")
        with contextlib.suppress(ValueError):
            since = datetime.fromisoformat(since).strftime("%d/%m %H:%M")
        reason = f" ({params['reason']})" if params.get("reason") else ""
        return Message(
            f"Media: {what} onbereikbaar",
            f"Geen verbinding met {what} sinds {since}{reason}.",
            4,
            ["warning", "video_camera"],
            link or "/camera",
            key,
        )
    if kind == "virus":
        virus = str(params.get("virus") or "een virus")[:80]
        return Message(
            "Media: virus gevonden",
            f"De virusscan vond {virus} in een geüpload bestand.",
            4,
            ["rotating_light"],
            "/beheer/plugins",
            f"virus:{virus}",
        )
    if kind == "media_damaged":
        # Bugfixronde 1 van 8/12 (app/media/integrity.py): zonder namen (ntfy gaat via de gsm)
        key = "beschadigd"
        if params.get("state") == "resolved":
            return Message(
                "Media: geen beschadigde bestanden meer",
                "Er zijn geen beschadigde bestanden meer in media.",
                3,
                ["white_check_mark", "floppy_disk"],
                link or "/beheer/media",
                key,
            )
        count = int(params.get("count") or 0)
        tail = {
            "started": " Opnieuw downloaden is gestart.",
            "paused": " Automatisch herstel staat op pauze (te veel tegelijk): kijk of de opslag"
            " in orde is en herstel ze in Beheer → Media.",
        }.get(str(params.get("auto") or ""), "")
        return Message(
            "Media: beschadigde bestanden",
            f"{count} bestand(en) in media missen stukken in de opslag.{tail}",
            4,
            ["warning", "floppy_disk"],
            link or "/beheer/media",
            key,
            dedup=f"{key}:{count}",
        )
    if kind == "weer":
        return _weer(params, link)
    return None


WEER_TAGS = {5: ["rotating_light"], 4: ["warning"], 3: ["warning"]}


def _weer(params: dict[str, Any], link: str | None) -> Message | None:
    """Plugin weer (app/weer/meldingen.py): waarschuwingen en eigen drempels met hun vaste
    probleem-ID; de ochtendsamenvatting en adviezen voor Thuis zijn persoonlijk (niet naar ntfy)."""
    state = params.get("state")
    pid = str(params.get("id") or "")
    if state not in ("open", "update", "resolved") or not pid:
        return None
    title = str(params.get("title") or "Weer")[:120]
    try:
        prio = min(5, max(1, int(params.get("prio") or 3)))
    except (TypeError, ValueError):
        prio = 3
    if state == "resolved":
        return Message(f"Opgelost: {title}", "Voorbij.", 1, ["opgelost"], link or "/weer", pid)
    return Message(
        title,
        str(params.get("text") or title)[:500],
        prio,
        [*WEER_TAGS.get(prio, ["warning"]), "cloud"],
        link or "/weer",
        pid,
        dedup=f"{pid}:{params.get('level') or ''}",
    )


def resolves(kind: str, params: dict[str, Any]) -> bool:
    """Of dit een "opgelost"-bericht is (alleen sturen als het probleem eerder gemeld is)."""
    return (kind == "backup" and params.get("state") != "failed") or (
        kind in ("insight", "camera_offline", "weer", "media_damaged")
        and params.get("state") == "resolved"
    )


# --- sturen, ontdubbelen, wachtrij ---

_sent: dict[str, float] = {}  # sleutel → monotonic van de laatste keer
_queue: list[tuple[Config, Message]] = []
_locks: dict[int, asyncio.Lock] = {}


def _lock() -> asyncio.Lock:
    """Eén slot per event loop (een commando draait elk zijn eigen asyncio.run)."""
    loop = asyncio.get_running_loop()
    return _locks.setdefault(id(loop), asyncio.Lock())


async def post(cfg: Config, msg: Message) -> tuple[bool, str]:
    """Eén bericht naar ntfy. (gelukt, uitleg); nooit een uitzondering."""
    import httpx

    payload: dict[str, Any] = {
        "topic": cfg.topic,
        "title": msg.title,
        "message": msg.body,
        "priority": msg.priority,
        "tags": msg.tags,
    }
    if msg.key:
        # De vaste probleem-ID (centraal meldingsysteem 8/12): een update of "Opgelost" met
        # dezelfde ID vervangt de melding in de ntfy-app en sluit het probleem in het
        # Meldingscentrum (plugin meldingen)
        payload["sequence_id"] = sequence_id(msg.key)
    if cfg.base:
        payload["click"] = cfg.base + (msg.link if msg.link.startswith("/") else "/" + msg.link)
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
            # JSON naar de wortel van de server: dan mogen titel en tekst gewoon UTF-8 zijn
            r = await client.post(
                cfg.url + "/", json=payload, headers={"Authorization": f"Bearer {cfg.token}"}
            )
    except Exception as exc:  # noqa: BLE001 - ntfy plat: de app werkt gewoon verder
        return False, type(exc).__name__
    if r.status_code >= 400:
        return False, f"HTTP {r.status_code}"
    return True, "ok"


async def _state(bind) -> dict[str, Any]:
    from app.models import Setting

    async with AsyncSession(bind) as session:
        row = await session.get(Setting, STATE_KEY)
        return dict(row.value) if row and isinstance(row.value, dict) else {}


async def _save_state(bind, value: dict[str, Any]) -> None:
    from app.models import Setting

    async with AsyncSession(bind) as session:
        row = await session.get(Setting, STATE_KEY)
        if row is None:
            session.add(Setting(key=STATE_KEY, value=value))
        else:
            row.value = value
        await session.commit()


async def deliver(cfg: Config, bind, msg: Message, *, resolved: bool = False) -> bool:
    """Ontdubbelen en sturen; wat niet aankwam, gaat in de wachtrij."""
    async with _lock():
        state = await _state(bind)
        firing = set(state.get("firing") or [])
        if msg.key:
            if resolved:
                if msg.key not in firing:
                    return False  # nooit gemeld: geen "opgelost"
                firing.discard(msg.key)
                _sent.pop(msg.key, None)
                for seen in [k for k in _sent if k.startswith(msg.key + ":")]:
                    _sent.pop(seen, None)
            else:
                seen = msg.dedup or msg.key
                last = _sent.get(seen)
                if last is not None and time.monotonic() - last < DEDUP_S:
                    return False
                _sent[seen] = time.monotonic()
                firing.add(msg.key)
            if firing != set(state.get("firing") or []):
                state["firing"] = sorted(firing)[-200:]
                await _save_state(bind, state)
    if resolved:
        # Opgelost = prioriteit 1 (gelukt/ruis) met de tag opgelost, en altijd sturen: anders
        # blijft het probleem open in het Meldingscentrum
        tags = ["opgelost", *(t for t in msg.tags if t not in ("opgelost", "white_check_mark"))]
        msg = replace(msg, priority=1, tags=tags)
    elif msg.priority < cfg.min_priority:
        return False
    ok, why = await post(cfg, msg)
    if not ok:
        log.warning("ntfy: %s niet verstuurd (%s), later opnieuw", msg.title, why)
        _queue.append((cfg, msg))
        del _queue[:-QUEUE_MAX]
    return ok


def sequence_id(key: str) -> str:
    """De probleem-ID voor ntfy (X-Sequence-ID): media-<sleutel> (letters, cijfers, - en _)."""
    return ("media-" + re.sub(r"[^A-Za-z0-9_-]+", "-", key).strip("-"))[:64]


def forward(state, bind, users, kind: str, params: dict[str, Any], link: str | None):
    """Haak notification_added. Zonder URL of token, of een melding die niet voor ntfy is: None."""
    cfg = config(state)
    if not cfg.on:
        return None
    msg = message_of(kind, params, link)
    if msg is None:
        return None
    return deliver(cfg, bind, msg, resolved=resolves(kind, params))


async def retry() -> int:
    """De wachtrij opnieuw proberen; het aantal dat nu aankwam."""
    done = 0
    while _queue:
        cfg, msg = _queue[0]
        ok, _ = await post(cfg, msg)
        if not ok:
            break
        _queue.pop(0)
        done += 1
    return done


async def announce_update(settings: Settings, cfg: Config, bind) -> bool:
    """Eén keer per commit: "platform bijgewerkt" (default). De eerste node die het ziet, stuurt."""
    commit = (settings.commit or "").strip()
    if not commit or not cfg.on:
        return False
    async with _lock():
        state = await _state(bind)
        if state.get("commit") == commit:
            return False
        first = "commit" not in state
        state["commit"] = commit
        await _save_state(bind, state)
    if first:
        return False  # de eerste keer met deze plugin: niets te melden
    msg = Message(
        "Media: platform bijgewerkt",
        f"Het platform draait nu commit {commit[:12]}.",
        2,
        ["arrows_counterclockwise"],
        "/beheer",
    )
    return await deliver(cfg, bind, msg)


async def loop(settings: Settings) -> None:
    """De taak van de plugin: na de start de update melden, daarna elke minuut de wachtrij."""
    from app import plugins
    from app.db import get_engine

    bind = get_engine(settings)
    try:
        await announce_update(settings, config(plugins.current()), bind)
    except Exception:  # noqa: BLE001
        log.exception("ntfy: update melden mislukt")
    while True:
        await asyncio.sleep(RETRY_S)
        try:
            await retry()
        except Exception:  # noqa: BLE001
            log.exception("ntfy: wachtrij mislukt")


def test_message() -> Message:
    return Message(
        "Media: testmelding",
        "Dit is een testmelding van het media-platform. Komt ze aan, dan werkt ntfy.",
        3,
        ["white_check_mark"],
        "/beheer/plugins",
    )
