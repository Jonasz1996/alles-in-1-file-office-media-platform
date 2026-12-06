"""Meldingen op je telefoon (plugin `ntfy`, docs/ntfy.md): eigen code die praat zoals een
ntfy-server, zodat de gratis ntfy-app (Android, iOS) of een browser de meldingen van het belletje
(app/notify.py) meteen toont, ook als de web-app dicht is. Geen ntfy-server of container nodig.

Elke gebruiker krijgt een geheim onderwerp (topic): wie het kent, leest de meldingen van die
gebruiker. Het staat in setting "ntfy_topics" ({topic: user_id}, geen migratie) en is pas
aangemaakt als de gebruiker het opvraagt in Account. Een nieuw onderwerp maakt het oude ongeldig.

Hier: onderwerpen, de tekst van een melding (zoals web/src/notify/api.ts, nl en en) en het
bericht in de vorm van ntfy (https://docs.ntfy.sh/subscribe/api/).
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification, Setting

KEY = "ntfy_topics"
PREFIX = "p"  # een onderwerp is "p" + 32 tekens: geen botsing met een ntfy-pad als "v1"


def new_topic() -> str:
    return PREFIX + secrets.token_hex(16)


async def _all(session: AsyncSession) -> tuple[Setting | None, dict[str, str]]:
    row = await session.get(Setting, KEY)
    return row, dict(row.value) if row and isinstance(row.value, dict) else {}


async def user_of(session: AsyncSession, topic: str) -> uuid.UUID | None:
    if not topic.startswith(PREFIX) or len(topic) != 33:
        return None
    _, topics = await _all(session)
    found = topics.get(topic)
    return uuid.UUID(found) if found else None


async def topic_of(session: AsyncSession, user_id: uuid.UUID, *, renew: bool = False) -> str:
    """Het onderwerp van deze gebruiker; maakt er een (of bij renew een nieuw) en commit."""
    row, topics = await _all(session)
    mine = [t for t, u in topics.items() if u == str(user_id)]
    if mine and not renew:
        return mine[0]
    for old in mine:
        del topics[old]
    topic = new_topic()
    topics[topic] = str(user_id)
    if row is None:
        session.add(Setting(key=KEY, value=topics))
    else:
        row.value = topics
    await session.commit()
    return topic


async def forget(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Geen meldingen meer naar de telefoon: het onderwerp weg."""
    row, topics = await _all(session)
    left = {t: u for t, u in topics.items() if u != str(user_id)}
    if row is not None and left != topics:
        row.value = left
        await session.commit()


_TEXT: dict[str, dict[str, str]] = {
    "nl": {
        "title": "Platform",
        "share": "{by} deelde “{name}” met je",
        "new_device": "Nieuwe aanmelding op je account vanaf {device}. Was jij dat niet? "
        "Wijzig je wachtwoord.",
        "quota": "Je opslag is voor {percent}% vol",
        "request.approved": "Je verzoek “{title}” is goedgekeurd",
        "request.declined": "Je verzoek “{title}” is afgewezen",
        "request.available": "“{title}” staat klaar om te kijken",
        "disk": "De datadisk van {node} is voor {percent}% vol",
        "task.whisper": "Ondertitels",
        "task.upscale": "Upscaling",
        "task.done": "{what} klaar: “{title}”",
        "task.failed": "{what} mislukt: “{title}”",
        "comment": "{by} schreef bij “{name}”: {text}",
        "mention": "{by} noemde je bij “{name}”: {text}",
        "insight.firing": "Inzichten: {name}{node} ({value})",
        "insight.resolved": "Inzichten: {name}{node} is weer normaal ({value})",
        "insight.on": " op {node}",
        "reminder": "Herinnering: {title}, {when} ({calendar})",
        "download.done": "Download klaar: {release} staat in {where}",
        "download.failed": "Download mislukt: {release}",
        "virus": "Virusscan: in “{name}” zit {virus}",
        "backup.done": "Reservekopie gelukt ({where})",
        "backup.failed": "Reservekopie mislukt",
        "unknown": "Melding",
    },
    "en": {
        "title": "Platform",
        "share": "{by} shared “{name}” with you",
        "new_device": "New sign-in to your account from {device}. Wasn't you? Change your "
        "password.",
        "quota": "Your storage is {percent}% full",
        "request.approved": "Your request “{title}” was approved",
        "request.declined": "Your request “{title}” was declined",
        "request.available": "“{title}” is ready to watch",
        "disk": "The data disk of {node} is {percent}% full",
        "task.whisper": "Subtitles",
        "task.upscale": "Upscaling",
        "task.done": "{what} done: “{title}”",
        "task.failed": "{what} failed: “{title}”",
        "comment": "{by} commented on “{name}”: {text}",
        "mention": "{by} mentioned you on “{name}”: {text}",
        "insight.firing": "Insights: {name}{node} ({value})",
        "insight.resolved": "Insights: {name}{node} is back to normal ({value})",
        "insight.on": " on {node}",
        "reminder": "Reminder: {title}, {when} ({calendar})",
        "download.done": "Download finished: {release} is in {where}",
        "download.failed": "Download failed: {release}",
        "virus": "Virus scan: “{name}” contains {virus}",
        "backup.done": "Backup succeeded ({where})",
        "backup.failed": "Backup failed",
        "unknown": "Notification",
    },
}

# Hoe dringend (ntfy: 1 tot 5) en welk icoontje (ntfy-tags worden emoji)
_PRIORITY = {"new_device": 4, "virus": 4, "disk": 4, "backup.failed": 4, "reminder": 4}
_TAGS = {
    "share": "link",
    "new_device": "warning",
    "quota": "floppy_disk",
    "request": "movie_camera",
    "disk": "warning",
    "task": "gear",
    "comment": "speech_balloon",
    "mention": "speech_balloon",
    "insight": "chart_with_upwards_trend",
    "reminder": "calendar",
    "download": "arrow_down",
    "virus": "rotating_light",
    "backup": "package",
}


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return ""


def lang_of(locale: str | None) -> str:
    return "en" if (locale or "").lower().startswith("en") else "nl"


def text(kind: str, params: dict[str, Any] | None, lang: str = "nl") -> tuple[str, str]:
    """(sleutel, zin) van een melding in deze taal; dezelfde zinnen als de web-app."""
    words = _TEXT[lang if lang in _TEXT else "nl"]
    p = _Safe({k: "" if v is None else str(v) for k, v in (params or {}).items()})
    state = p["state"]
    reason = f" ({p['reason']})" if p["reason"] else ""
    if kind == "request":
        key = f"request.{state if state in ('available', 'declined') else 'approved'}"
        return key, words[key].format_map(p) + (reason if state == "declined" else "")
    if kind == "insight":
        node = words["insight.on"].format(node=p["node"]) if p["node"] else ""
        key = "insight.resolved" if state == "resolved" else "insight.firing"
        return key, words[key].format_map(_Safe({**p, "node": node}))
    if kind == "task":
        what = words["task.upscale" if p["task"] == "upscale" else "task.whisper"]
        key = "task.failed" if state == "failed" else "task.done"
        out = words[key].format_map(_Safe({**p, "what": what}))
        return key, out + (reason if state == "failed" else "")
    if kind in ("download", "backup"):
        key = f"{kind}.{'failed' if state == 'failed' else 'done'}"
        return key, words[key].format_map(p) + (reason if state == "failed" else "")
    if kind == "reminder":
        when = p["at"]
        try:
            when = datetime.fromisoformat(when).strftime("%d/%m %H:%M") if when else ""
        except ValueError:
            pass
        return kind, words[kind].format_map(_Safe({**p, "when": when}))
    if kind in words:
        return kind, words[kind].format_map(p)
    return "unknown", words["unknown"]


def message(n: Notification, topic: str, lang: str, base: str = "") -> dict[str, Any]:
    """Een melding als ntfy-bericht (event "message")."""
    key, body = text(n.kind, n.params, lang)
    out: dict[str, Any] = {
        "id": n.id.hex,
        "time": int(n.at.timestamp()),
        "event": "message",
        "topic": topic,
        "title": _TEXT[lang]["title"],
        "message": body,
        "priority": _PRIORITY.get(key, _PRIORITY.get(n.kind, 3)),
    }
    if tag := _TAGS.get(n.kind):
        out["tags"] = [tag]
    if n.link and base:
        out["click"] = base.rstrip("/") + n.link
    return out
