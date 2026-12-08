#!/usr/bin/env python3
"""De camera-opnemer (plugin camera, docs/camera.md): neemt RTSP- en ONVIF-camera's op naar een
lokale map, met bewegingsdetectie, en dient de opnames aan de app.

Draait los: als container (infra/camera/Dockerfile, arm64 en amd64) of gewoon als proces met
python3 en ffmpeg (Debian: `apt install python3 ffmpeg`). Alleen de standaardbibliotheek van
Python. De opnames blijven op de schijf van deze machine (bv. de SSD van een Raspberry Pi), dus
niet in SeaweedFS: video drie keer kopiëren kost te veel ruimte.

Omgeving (alle met een standaard, behalve het token):

- CAMERA_TOKEN       verplicht; de app stuurt het als `Authorization: Bearer <token>`
- CAMERA_DATA        de map voor opnames, beelden en instellingen (standaard /data)
- CAMERA_PORT        de poort van de HTTP-API (standaard 8640)
- CAMERA_BIND        het adres (standaard 0.0.0.0)
- CAMERA_SEGMENT_S   de lengte van één opnamestuk in seconden (standaard 60)
- CAMERA_MIN_FREE_GB zoveel GB blijft altijd vrij: de oudste opnames gaan eerst (standaard 20)
- CAMERA_DETECT_FPS  beelden per seconde voor de bewegingsdetectie (standaard 3)
- CAMERA_FFMPEG      het programma ffmpeg (standaard ffmpeg)
- CAMERA_DOWN_AFTER_S zo lang geen beeld = onbereikbaar in /status (standaard 60)

Per camera twee ffmpeg-processen:

1. opnemen: de stream ongewijzigd (`-c:v copy`, geen decoderen, weinig CPU) in stukken van
   CAMERA_SEGMENT_S seconden: <data>/rec/<camera>/<JJJJ-MM-DD>/<UUMMSS>.mp4 (UTC). Gefragmenteerde
   mp4, dus ook een stuk dat nog loopt, speelt af in de browser;
2. kijken: een kleinere stream (de substream als die er is) gedecodeerd op CAMERA_DETECT_FPS: een
   grijs beeld van 160×90 voor de bewegingsdetectie hier, en <data>/live/<camera>.jpg (640 breed)
   voor het live beeld in de app.

Beweging = genoeg pixels die genoeg veranderen tegenover het vorige beeld (`changed_fraction`),
een paar beelden na elkaar. Een gebeurtenis staat in <data>/events.db (sqlite), met een beeld
van het drukste moment.

Geeft een camera DOWN_AFTER_S geen beeld, dan staat in /status `down_since` (het laatste beeld) en
`reason`: de laatste fout van ffmpeg of ONVIF in gewone woorden (`explain`). Het log krijgt bij
elke stop van ffmpeg de foutregel erbij. ONVIF opvragen (`probe`) probeert, als er op de gegeven
poort geen ONVIF is, de poorten van andere merken (ONVIF_PORTS).

Elke minuut ruimt de huisbewaarder op: ouder dan de bewaartijd van de camera weg; bij de stand
"beweging" alle stukken zonder beweging (met 10 s marge); en als de schijf te vol raakt, de oudste
stukken van alle camera's. Nooit wat vastgezet is (1.2): een vastgezet stuk tijd (tabel pin in
events.db) blijft staan met zijn bewegingen, tot je het losmaakt.

Opnames beheren (1.2, Jonas 8-12): per uur hoeveel er is (`/hours`), een stuk tijd als één mp4
(`/clip.mp4`, de stukken achter elkaar met ffmpeg, zonder hercoderen), vastzetten en losmaken
(`/pins`) en verwijderen (`/delete`, nooit wat vastgezet is of nog geschreven wordt).
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
import xml.etree.ElementTree as ET
from collections import deque
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit, urlunsplit
from xml.sax.saxutils import escape

VERSION = "1.2.0"

DATA = Path(os.environ.get("CAMERA_DATA", "/data"))
PORT = int(os.environ.get("CAMERA_PORT", "8640"))
BIND = os.environ.get("CAMERA_BIND", "0.0.0.0")
TOKEN = os.environ.get("CAMERA_TOKEN", "")
SEGMENT_S = int(os.environ.get("CAMERA_SEGMENT_S", "60"))
MIN_FREE = float(os.environ.get("CAMERA_MIN_FREE_GB", "20")) * 1024**3
DETECT_FPS = float(os.environ.get("CAMERA_DETECT_FPS", "3"))
FFMPEG = os.environ.get("CAMERA_FFMPEG", "ffmpeg")
# Alleen voor tests: een bestand als camera (file:...), in een lus afgespeeld
ALLOW_FILE = os.environ.get("CAMERA_ALLOW_FILE") == "1"

DETECT_W, DETECT_H = 160, 90
# Zoveel van het beeld tegelijk anders: het licht (dag/nacht, IR aan), geen beweging
LIGHT_SWITCH = 0.85
# Een stuk blijft bij de stand "beweging" als er een gebeurtenis is binnen deze marge
PAD_S = 10.0
# Een stuk dat nog niet zo lang dicht is, laat de huisbewaarder staan
SETTLE_S = 120.0
# Camera's die niet meer in de instellingen staan: hun opnames blijven nog zoveel dagen
ORPHAN_DAYS = 7
JANITOR_S = 60.0
# Zo lang geen beeld van een camera = onbereikbaar (in /status: down_since)
DOWN_AFTER_S = float(os.environ.get("CAMERA_DOWN_AFTER_S", "60"))
# ONVIF: de tijd voor één verzoek, en voor het uitproberen van de poorten van andere merken
ONVIF_TIMEOUT = 8.0
QUICK_TIMEOUT = 3.0
# De ONVIF-poorten die merken vaak gebruiken (docs/camera.md): de meeste 80, Reolink 8000,
# TP-Link Tapo en VIGI 2020, Foscam 888, sommige 8080 of 8899 (XMEye).
ONVIF_PORTS = (80, 8000, 2020, 888, 8080, 8899)

CAMERA_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SEGMENT = re.compile(r"^\d{6}\.mp4$")
# Een clip (downloaden, kopiëren): hoogstens zo lang; een stuk dat zo kort geleden nog
# geschreven werd, blijft bij verwijderen staan (ffmpeg schrijft het nog)
CLIP_MAX_S = 86400.0
OPEN_S = 10.0
PIN_MAX_S = 31 * 86400.0
MODES = ("continu", "beweging", "geen")
SCHEMES = ("rtsp", "rtsps", "http", "https")


def log(msg: str) -> None:
    print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


# --- instellingen ------------------------------------------------------------------------------

MOTION_DEFAULT = {"enabled": True, "percent": 1.0, "pixel": 25, "min_frames": 2, "post_s": 10}


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _url(v: Any, field: str) -> str:
    s = str(v or "").strip()
    if not s:
        return ""
    if ALLOW_FILE and s.startswith("file:"):
        return s
    if urlsplit(s).scheme.lower() not in SCHEMES or not urlsplit(s).hostname:
        raise ValueError(f"{field}: een adres met rtsp://, rtsps://, http:// of https:// nodig")
    return s


def clean_camera(raw: dict[str, Any]) -> dict[str, Any]:
    """Eén camera uit de instellingen, gecontroleerd en met de standaarden ingevuld."""
    if not isinstance(raw, dict):
        raise ValueError("camera: een object nodig")
    cid = str(raw.get("id", "")).strip().lower()
    if not CAMERA_ID.match(cid):
        raise ValueError(f"id {cid!r}: kleine letters, cijfers en -, hoogstens 32 tekens")
    onvif_raw = raw.get("onvif") or {}
    onvif = {
        "host": str(onvif_raw.get("host", "")).strip(),
        "port": int(_num(onvif_raw.get("port"), 1, 65535, 80)),
        "profile": str(onvif_raw.get("profile", "")).strip(),
    }
    url = _url(raw.get("url"), "url")
    if not url and not onvif["host"]:
        raise ValueError(f"{cid}: een stream-adres of een ONVIF-adres nodig")
    if onvif["host"] and not re.match(r"^[A-Za-z0-9.\-:\[\]]+$", onvif["host"]):
        raise ValueError(f"{cid}: ONVIF-adres ongeldig")
    m = raw.get("motion") or {}
    mode = raw.get("mode", "beweging")
    if mode not in MODES:
        raise ValueError(f"{cid}: stand moet een van {', '.join(MODES)} zijn")
    motion = {
        "enabled": bool(m.get("enabled", MOTION_DEFAULT["enabled"])),
        "percent": _num(m.get("percent"), 0.05, 50, MOTION_DEFAULT["percent"]),
        "pixel": int(_num(m.get("pixel"), 5, 120, MOTION_DEFAULT["pixel"])),
        "min_frames": int(_num(m.get("min_frames"), 1, 30, MOTION_DEFAULT["min_frames"])),
        "post_s": _num(m.get("post_s"), 2, 300, MOTION_DEFAULT["post_s"]),
    }
    if mode == "beweging":
        motion["enabled"] = True
    brand = str(raw.get("brand") or "").strip().lower()
    return {
        "id": cid,
        "name": str(raw.get("name") or cid).strip()[:80],
        "enabled": bool(raw.get("enabled", True)),
        "url": url,
        "detect_url": _url(raw.get("detect_url"), "detect_url"),
        "username": str(raw.get("username", "")).strip()[:120],
        "password": str(raw.get("password", ""))[:200],
        "onvif": onvif,
        "mode": mode,
        "retention_days": int(_num(raw.get("retention_days"), 1, 3650, 7)),
        "motion": motion,
        # Voor de app (de opnemer doet er niets mee); merk: voorbeelden en ONVIF-poort in beheer
        "brand": brand if re.match(r"^[a-z0-9-]{0,20}$", brand) else "",
        "notify": bool(raw.get("notify", False)),
        "visible_to_all": bool(raw.get("visible_to_all", False)),
    }


def clean_config(raw: Any, old: dict[str, Any] | None = None) -> dict[str, Any]:
    """De hele instellingen. Een leeg wachtwoord houdt het oude van dezelfde camera."""
    if not isinstance(raw, dict) or not isinstance(raw.get("cameras", []), list):
        raise ValueError("{'cameras': [...]} nodig")
    before = {c["id"]: c for c in (old or {}).get("cameras", [])}
    cams: list[dict[str, Any]] = []
    for item in raw.get("cameras", []):
        cam = clean_camera(item)
        if any(c["id"] == cam["id"] for c in cams):
            raise ValueError(f"id {cam['id']} staat er twee keer")
        if not cam["password"] and cam["id"] in before and not item.get("clear_password"):
            cam["password"] = before[cam["id"]]["password"]
        cams.append(cam)
    if len(cams) > 64:
        raise ValueError("hoogstens 64 camera's")
    return {"cameras": cams}


def public_config(config: dict[str, Any]) -> dict[str, Any]:
    """Zonder wachtwoorden (ook niet in een adres): wat de app te zien krijgt."""
    out = []
    for c in config["cameras"]:
        c = dict(c)
        c["has_password"] = bool(c.pop("password"))
        c["url"] = hide_password(c["url"])
        c["detect_url"] = hide_password(c["detect_url"])
        out.append(c)
    return {"cameras": out}


def hide_password(url: str) -> str:
    parts = urlsplit(url)
    if parts.password is None:
        return url
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    return urlunsplit(parts._replace(netloc=f"{parts.username}:***@{host}"))


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.config: dict[str, Any] = {"cameras": []}
        if path.exists():
            try:
                self.config = clean_config(json.loads(path.read_text("utf-8")))
            except (OSError, ValueError) as e:
                log(f"instellingen niet gelezen ({e}); leeg begonnen")

    def save(self, raw: Any) -> dict[str, Any]:
        with self.lock:
            config = clean_config(raw, self.config)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(config, indent=1), "utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.path)
            self.config = config
            return config

    def camera(self, cid: str) -> dict[str, Any] | None:
        return next((c for c in self.config["cameras"] if c["id"] == cid), None)


def with_login(url: str, user: str, password: str) -> str:
    """Gebruiker en wachtwoord in het adres zetten, als het adres er nog geen heeft."""
    if not user or not url or url.startswith("file:"):
        return url
    parts = urlsplit(url)
    if parts.username:
        return url
    login = quote(user, safe="") + (":" + quote(password, safe="") if password else "")
    return urlunsplit(parts._replace(netloc=f"{login}@{parts.netloc}"))


# --- gebeurtenissen ----------------------------------------------------------------------------


class Events:
    """Bewegingen in sqlite: id, camera, begin, einde (laatste beweging), piek, open."""

    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.Lock()
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS event (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "camera TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL, "
            "score REAL NOT NULL DEFAULT 0, open INTEGER NOT NULL DEFAULT 1)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS event_cam ON event (camera, start)")
        # Vastgezette stukken tijd (1.2): de huisbewaarder laat ze staan
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS pin (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "camera TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL, "
            "note TEXT NOT NULL DEFAULT '', created REAL NOT NULL)"
        )
        self.db.execute("CREATE INDEX IF NOT EXISTS pin_cam ON pin (camera, start)")
        # Na een herstart loopt er niets meer
        self.db.execute("UPDATE event SET open = 0 WHERE open = 1")

    def start(self, cam: str, at: float, score: float) -> int:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO event (camera, start, end, score) VALUES (?, ?, ?, ?)",
                (cam, at, at, score),
            )
            return int(cur.lastrowid or 0)

    def update(self, eid: int, end: float, score: float, done: bool = False) -> None:
        with self.lock:
            self.db.execute(
                "UPDATE event SET end = MAX(end, ?), score = MAX(score, ?), open = ? WHERE id = ?",
                (end, score, 0 if done else 1, eid),
            )

    @staticmethod
    def _row(r: tuple) -> dict[str, Any]:
        return {
            "id": r[0],
            "camera": r[1],
            "start": r[2],
            "end": r[3],
            "score": round(r[4], 4),
            "open": bool(r[5]),
        }

    def after(self, after_id: int, limit: int = 100) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT id, camera, start, end, score, open FROM event WHERE id > ? "
                "ORDER BY id LIMIT ?",
                (after_id, limit),
            ).fetchall()
        return [self._row(r) for r in rows]

    def last_id(self) -> int:
        with self.lock:
            return int(self.db.execute("SELECT COALESCE(MAX(id), 0) FROM event").fetchone()[0])

    def between(self, cam: str, frm: float, to: float) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT id, camera, start, end, score, open FROM event "
                "WHERE camera = ? AND start < ? AND end > ? ORDER BY start",
                (cam, to, frm),
            ).fetchall()
        return [self._row(r) for r in rows]

    def get(self, eid: int) -> dict[str, Any] | None:
        with self.lock:
            r = self.db.execute(
                "SELECT id, camera, start, end, score, open FROM event WHERE id = ?", (eid,)
            ).fetchone()
        return self._row(r) if r else None

    # Een beweging die een vastgezet stuk raakt (met de marge van de opnames), blijft staan
    _UNPINNED = (
        "NOT EXISTS (SELECT 1 FROM pin WHERE pin.camera = event.camera "
        "AND pin.start < event.end + ? AND pin.end > event.start - ?)"
    )

    def older(self, cam: str, before: float) -> list[int]:
        where = f"camera = ? AND end < ? AND open = 0 AND {self._UNPINNED}"
        args = (cam, before, PAD_S, PAD_S)
        with self.lock:
            rows = self.db.execute(f"SELECT id FROM event WHERE {where}", args).fetchall()
            self.db.execute(f"DELETE FROM event WHERE {where}", args)
        return [r[0] for r in rows]

    def delete_within(self, cam: str, frm: float, to: float) -> list[int]:
        """De bewegingen helemaal binnen [frm, to) weg (niet wat vastgezet is); geeft hun id's."""
        where = f"camera = ? AND start >= ? AND end <= ? AND open = 0 AND {self._UNPINNED}"
        args = (cam, frm, to, PAD_S, PAD_S)
        with self.lock:
            rows = self.db.execute(f"SELECT id FROM event WHERE {where}", args).fetchall()
            self.db.execute(f"DELETE FROM event WHERE {where}", args)
        return [r[0] for r in rows]

    def per_hour(self, cam: str) -> dict[int, int]:
        """Het aantal bewegingen per uur (begin van het uur in Unix-seconden, UTC)."""
        with self.lock:
            rows = self.db.execute(
                "SELECT CAST(start / 3600 AS INTEGER) * 3600, COUNT(*) FROM event "
                "WHERE camera = ? GROUP BY 1",
                (cam,),
            ).fetchall()
        return {int(h): int(n) for h, n in rows}

    # -- vastzetten --

    @staticmethod
    def _pin(r: tuple) -> dict[str, Any]:
        return {"id": r[0], "start": r[1], "end": r[2], "note": r[3], "created": r[4]}

    def pins(self, cam: str, frm: float | None = None, to: float | None = None) -> list[dict]:
        """De vastgezette stukken van een camera (die [frm, to) raken, als gegeven)."""
        lo = -1.0 if frm is None else frm
        hi = 1e18 if to is None else to
        with self.lock:
            rows = self.db.execute(
                "SELECT id, start, end, note, created FROM pin "
                "WHERE camera = ? AND start < ? AND end > ? ORDER BY start",
                (cam, hi, lo),
            ).fetchall()
        return [self._pin(r) for r in rows]

    def pin(self, cam: str, start: float, end: float, note: str, now: float) -> dict[str, Any]:
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO pin (camera, start, end, note, created) VALUES (?, ?, ?, ?, ?)",
                (cam, start, end, note, now),
            )
            pid = int(cur.lastrowid or 0)
        return {"id": pid, "start": start, "end": end, "note": note, "created": now}

    def unpin(self, cam: str, pid: int) -> bool:
        with self.lock:
            cur = self.db.execute("DELETE FROM pin WHERE camera = ? AND id = ?", (cam, pid))
        return cur.rowcount > 0


# --- beweging ----------------------------------------------------------------------------------


def changed_fraction(prev: bytes, cur: bytes, pixel: int) -> float:
    """Welk deel van de pixels meer dan `pixel` (0-255) veranderde tegenover het vorige beeld."""
    n = len(cur)
    if not n or len(prev) != n:
        return 0.0
    changed = sum(1 for a, b in zip(prev, cur, strict=True) if a - b > pixel or b - a > pixel)
    return changed / n


class Motion:
    """Van beelden naar "start", "update" en "end".

    Beweging begint na `min_frames` bewegende beelden na elkaar en eindigt `post_s` seconden na
    de laatste. Bijna het hele beeld anders (LIGHT_SWITCH) = het licht, geen beweging.
    """

    def __init__(self, percent: float, pixel: int, min_frames: int, post_s: float) -> None:
        self.threshold = percent / 100.0
        self.pixel = pixel
        self.min_frames = min_frames
        self.post_s = post_s
        self.prev: bytes | None = None
        self.hits = 0
        self.active = False
        self.last = 0.0

    def feed(self, frame: bytes, now: float) -> tuple[str | None, float]:
        if self.prev is None:
            self.prev = frame
            return None, 0.0
        f = changed_fraction(self.prev, frame, self.pixel)
        self.prev = frame
        moving = self.threshold <= f < LIGHT_SWITCH
        if moving:
            self.hits += 1
            if self.hits >= self.min_frames:
                self.last = now
                if not self.active:
                    self.active = True
                    return "start", f
                return "update", f
        else:
            self.hits = 0
        if self.active and now - self.last > self.post_s:
            self.active = False
            return "end", f
        return None, f


# --- opnames op schijf -------------------------------------------------------------------------


def rec_dir(cam: str) -> Path:
    return DATA / "rec" / cam


def day_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%d")


def ensure_days(cam: str, now: float | None = None) -> None:
    """Vandaag en morgen (UTC) aanmaken: ffmpeg maakt geen mappen, en een nieuw stuk om middernacht
    moet zijn map al hebben."""
    now = time.time() if now is None else now
    for ts in (now, now + 86400):
        (rec_dir(cam) / day_of(ts)).mkdir(parents=True, exist_ok=True)


def segment_start(day: str, name: str) -> float:
    return datetime.strptime(f"{day} {name[:6]}", "%Y-%m-%d %H%M%S").replace(tzinfo=UTC).timestamp()


def segments(cam: str, frm: float, to: float) -> list[dict[str, Any]]:
    """De stukken die [frm, to) raken: naam (dag/stuk), begin, einde (= laatste schrijftijd)."""
    out: list[dict[str, Any]] = []
    base = rec_dir(cam)
    d = datetime.fromtimestamp(frm, UTC).date() - timedelta(days=1)
    last = datetime.fromtimestamp(to, UTC).date()
    while d <= last:
        day = d.isoformat()
        d += timedelta(days=1)
        try:
            names = sorted(os.listdir(base / day))
        except OSError:
            continue
        for name in names:
            if not SEGMENT.match(name):
                continue
            try:
                st = os.stat(base / day / name)
            except OSError:
                continue
            if st.st_size == 0:
                continue
            start = segment_start(day, name)
            end = max(start + 1, st.st_mtime)
            if start < to and end > frm:
                out.append(
                    {"name": f"{day}/{name}", "start": start, "end": end, "size": st.st_size}
                )
    return out


def pinned(start: float, end: float, pins: list[dict[str, Any]]) -> bool:
    """Raakt het stuk [start, end) een vastgezet stuk tijd?"""
    return any(p["start"] < end and p["end"] > start for p in pins)


def _span(day: str, path: Path) -> tuple[float, float] | None:
    """Begin en einde (laatste schrijftijd) van een stuk op schijf, of None."""
    try:
        st = path.stat()
    except OSError:
        return None
    start = segment_start(day, path.name)
    return start, max(start + 1, st.st_mtime)


def hours(cam: str, events: Events) -> list[dict[str, Any]]:
    """Per uur (UTC, begin in Unix-seconden) hoeveel er is: stukken, seconden, bytes en
    bewegingen. De web-app maakt er dagen in de tijdzone van de gebruiker van."""
    out: dict[int, dict[str, Any]] = {}

    def bucket(h: int) -> dict[str, Any]:
        return out.setdefault(h, {"start": h, "segments": 0, "seconds": 0, "bytes": 0, "events": 0})

    base = rec_dir(cam)
    for day in _listdir(base):
        if not DAY.match(day):
            continue
        for name in _listdir(base / day):
            if not SEGMENT.match(name):
                continue
            try:
                st = os.stat(base / day / name)
            except OSError:
                continue
            if st.st_size == 0:
                continue
            start = segment_start(day, name)
            b = bucket(int(start // 3600 * 3600))
            b["segments"] += 1
            b["seconds"] += round(max(1.0, min(st.st_mtime - start, 2.0 * SEGMENT_S)))
            b["bytes"] += st.st_size
    for h, n in events.per_hour(cam).items():
        bucket(h)["events"] += n
    return [out[h] for h in sorted(out)]


def delete_range(cam: str, frm: float, to: float, events: Events, now: float) -> dict[str, int]:
    """De stukken die in [frm, to) beginnen weg, en de bewegingen helemaal daarbinnen. Nooit wat
    vastgezet is, en niet het stuk dat ffmpeg nog schrijft."""
    pins = events.pins(cam)
    out = {"deleted": 0, "bytes": 0, "pinned": 0, "open": 0, "events": 0}
    for s in segments(cam, frm, to):
        if not frm <= s["start"] < to:
            continue
        if pinned(s["start"], s["end"], pins):
            out["pinned"] += 1
        elif s["end"] > now - OPEN_S:
            out["open"] += 1
        else:
            out["bytes"] += _unlink(rec_dir(cam) / s["name"])
            out["deleted"] += 1
    ids = events.delete_within(cam, frm, to)
    _drop_event_images(cam, ids)
    out["events"] = len(ids)
    return out


def first_recording(cam: str) -> float | None:
    base = rec_dir(cam)
    try:
        days = sorted(d for d in os.listdir(base) if DAY.match(d))
    except OSError:
        return None
    for day in days:
        names = sorted(n for n in os.listdir(base / day) if SEGMENT.match(n))
        if names:
            return segment_start(day, names[0])
    return None


# --- ffmpeg ------------------------------------------------------------------------------------


def _input(url: str) -> list[str]:
    if url.startswith("file:"):
        return ["-re", "-stream_loop", "-1", "-i", url[5:]]
    scheme = urlsplit(url).scheme.lower()
    if scheme in ("rtsp", "rtsps"):
        # TCP: geen verloren pakketten (grijze vlekken) over wifi; timeout in microseconden
        return ["-rtsp_transport", "tcp", "-timeout", "10000000", "-i", url]
    return ["-rw_timeout", "10000000", "-i", url]


def record_cmd(url: str, cam: str, segment_s: int = SEGMENT_S) -> list[str]:
    pattern = str(rec_dir(cam) / "%Y-%m-%d" / "%H%M%S.mp4")
    return [
        FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error",
        *_input(url),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "64k",
        "-f", "segment", "-segment_time", str(segment_s), "-segment_atclocktime", "1",
        "-reset_timestamps", "1", "-strftime", "1", "-segment_format", "mp4",
        "-segment_format_options", "movflags=+frag_keyframe+empty_moov+default_base_moof",
        pattern,
    ]  # fmt: skip


def detect_cmd(url: str, live: Path, fps: float = DETECT_FPS) -> list[str]:
    graph = (
        f"[0:v]fps={fps},split=2[m][j];"
        f"[m]scale={DETECT_W}:{DETECT_H},format=gray[g];"
        r"[j]scale=w=min(640\,iw):h=-2[s]"
    )
    return [
        FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error",
        *_input(url), "-an", "-filter_complex", graph,
        "-map", "[g]", "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1",
        "-map", "[s]", "-f", "image2", "-update", "1", "-atomic_writing", "1", "-q:v", "6",
        str(live),
    ]  # fmt: skip


# Een foutregel van ffmpeg in gewone woorden (voor het log, /status en de melding in de app)
FFMPEG_HINTS = (
    (r"\b40[13]\b|Unauthorized|Forbidden", "gebruiker of wachtwoord klopt niet"),
    (r"\b404\b|Not Found", "dat pad bestaat niet op de camera (zie de voorbeelden per merk)"),
    (r"Connection refused", "niets luistert op die poort: staat RTSP aan op de camera?"),
    (
        r"timed out|No route to host|Host is unreachable|Network is unreachable"
        r"|Name or service not known|Temporary failure in name resolution",
        "camera onbereikbaar: stroom, netwerk of IP-adres nagaan",
    ),
    (r"Invalid data found|could not find codec|no video", "geen bruikbare video op dit adres"),
    (r"End of file|Connection reset|Broken pipe", "de camera verbrak de verbinding"),
    (r"\b5XX\b|returned 5\d\d", "fout in de camera zelf"),
)


def clean_line(line: str) -> str:
    """Zonder het voorvoegsel "[rtsp @ 0x55d…]" van ffmpeg."""
    return re.sub(r"^\[[^\]]* @ 0x[0-9a-f]+\]\s*", "", line.strip())


def explain(line: str) -> str:
    for pattern, hint in FFMPEG_HINTS:
        if re.search(pattern, line, re.IGNORECASE):
            return hint
    return ""


# --- ONVIF -------------------------------------------------------------------------------------


class OnvifError(Exception):
    """kind: auth (gebruiker of wachtwoord), missing (antwoordt, maar geen ONVIF op die poort),
    refused (niets op die poort), timeout, unreachable (geen weg naar de camera), other."""

    def __init__(self, message: str, kind: str = "other") -> None:
        super().__init__(message)
        self.kind = kind


# Op deze poort is er geen ONVIF: een andere poort kan wel (probe)
WRONG_PORT = ("missing", "refused")
# De camera zelf antwoordt niet: dan heeft een andere poort ook geen zin
NO_DEVICE = ("timeout", "unreachable")


def host_port(host: str, port: int) -> str:
    """host:poort, een IPv6-adres tussen haken."""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"{host}:{port}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _all(root: ET.Element, name: str) -> list[ET.Element]:
    return [e for e in root.iter() if _local(e.tag) == name]


def _text(root: ET.Element | None, name: str) -> str:
    if root is None:
        return ""
    for e in root.iter():
        if _local(e.tag) == name and e.text:
            return e.text.strip()
    return ""


def ws_security(user: str, password: str, now: datetime, nonce: bytes) -> str:
    """De WS-UsernameToken met PasswordDigest = base64(sha1(nonce + created + wachtwoord))."""
    created = now.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    digest = base64.b64encode(
        hashlib.sha1(nonce + created.encode() + password.encode()).digest()  # noqa: S324 - ONVIF
    ).decode()
    wsse = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
    wsu = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
    prof = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0"
    enc = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0"
    return (
        f'<s:Header><Security s:mustUnderstand="1" xmlns="{wsse}"><UsernameToken>'
        f"<Username>{escape(user)}</Username>"
        f'<Password Type="{prof}#PasswordDigest">{digest}</Password>'
        f'<Nonce EncodingType="{enc}#Base64Binary">{base64.b64encode(nonce).decode()}</Nonce>'
        f'<Created xmlns="{wsu}">{created}</Created>'
        "</UsernameToken></Security></s:Header>"
    )


class Onvif:
    def __init__(
        self, host: str, port: int, user: str, password: str, timeout: float = ONVIF_TIMEOUT
    ) -> None:
        self.where = host_port(host, port)
        self.device = f"http://{self.where}/onvif/device_service"
        self.user = user
        self.password = password
        self.timeout = timeout
        self.offset = timedelta(0)

    def call(self, url: str, body: str, auth: bool = True) -> ET.Element:
        header = ""
        if auth and self.user:
            header = ws_security(
                self.user, self.password, datetime.now(UTC) + self.offset, os.urandom(16)
            )
        envelope = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">'
            f"{header}<s:Body>{body}</s:Body></s:Envelope>"
        )
        req = urllib.request.Request(
            url, data=envelope.encode(),
            headers={"Content-Type": "application/soap+xml; charset=utf-8"},
        )  # fmt: skip
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:  # noqa: S310 - beheerder
                return ET.fromstring(r.read())
        except urllib.error.HTTPError as e:
            reason = ""
            with contextlib.suppress(Exception):
                reason = _text(ET.fromstring(e.read()), "Text")
            if e.code in (400, 401, 500) and ("auth" in reason.lower() or e.code == 401):
                raise OnvifError("ONVIF: gebruiker of wachtwoord klopt niet", "auth") from e
            if e.code in (404, 405):
                # Bv. een Reolink op poort 80: de webserver antwoordt, ONVIF zit op 8000
                raise OnvifError(
                    f"ONVIF: {self.where} antwoordt, maar zonder ONVIF (fout {e.code})", "missing"
                ) from e
            raise OnvifError(f"ONVIF: fout {e.code} {reason}".strip()) from e
        except ET.ParseError as e:
            raise OnvifError(f"ONVIF: {self.where} gaf geen ONVIF-antwoord", "missing") from e
        except (urllib.error.URLError, OSError) as e:
            raw = e.reason if isinstance(e, urllib.error.URLError) else e
            if isinstance(raw, ConnectionRefusedError):
                raise OnvifError(
                    f"ONVIF: niets luistert op {self.where} (verbinding geweigerd)", "refused"
                ) from e
            if isinstance(raw, TimeoutError):
                raise OnvifError(
                    f"ONVIF: geen antwoord van {self.where} binnen {self.timeout:.0f} s: staat de "
                    "camera aan en klopt het IP-adres?",
                    "timeout",
                ) from e
            raise OnvifError(f"ONVIF: {self.where} onbereikbaar ({raw})", "unreachable") from e

    def sync_clock(self) -> None:
        """De klok van de camera: een digest met een verkeerde tijd wordt geweigerd. Is er op
        deze poort geen ONVIF (of geen camera), dan meteen die fout; een camera die ook hiervoor
        een login vraagt, mag."""
        try:
            root = self.call(
                self.device,
                '<GetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl"/>',
                auth=False,
            )
        except OnvifError as e:
            if e.kind in WRONG_PORT + NO_DEVICE:
                raise
            return
        utc = next(iter(_all(root, "UTCDateTime")), None)
        if utc is not None:
            with contextlib.suppress(ValueError):
                parts = [int(_text(utc, n) or 0) for n in ("Year", "Month", "Day")]
                parts += [int(_text(utc, n) or 0) for n in ("Hour", "Minute", "Second")]
                cam = datetime(*parts, tzinfo=UTC)  # type: ignore[misc]
                self.offset = cam - datetime.now(UTC)

    def media_url(self) -> str:
        try:
            root = self.call(
                self.device,
                '<GetCapabilities xmlns="http://www.onvif.org/ver10/device/wsdl">'
                "<Category>Media</Category></GetCapabilities>",
            )
        except OnvifError:
            raise
        media = next(iter(_all(root, "Media")), None)
        return _text(media, "XAddr") or self.device

    def info(self) -> dict[str, str]:
        try:
            root = self.call(
                self.device,
                '<GetDeviceInformation xmlns="http://www.onvif.org/ver10/device/wsdl"/>',
            )
        except OnvifError:
            return {}
        return {"manufacturer": _text(root, "Manufacturer"), "model": _text(root, "Model")}

    def profiles(self) -> list[dict[str, Any]]:
        self.sync_clock()
        media = self.media_url()
        root = self.call(media, '<GetProfiles xmlns="http://www.onvif.org/ver10/media/wsdl"/>')
        out = []
        for p in _all(root, "Profiles"):
            token = p.get("token", "")
            enc = next(iter(_all(p, "VideoEncoderConfiguration")), None)
            res = next(iter(_all(enc, "Resolution")), None) if enc is not None else None
            item: dict[str, Any] = {
                "token": token,
                "name": _text(p, "Name") or token,
                "encoding": _text(enc, "Encoding"),
                "width": int(_text(res, "Width") or 0),
                "height": int(_text(res, "Height") or 0),
                "stream_uri": "",
                "snapshot_uri": "",
            }
            setup = (
                '<StreamSetup><Stream xmlns="http://www.onvif.org/ver10/schema">RTP-Unicast</Stream>'
                '<Transport xmlns="http://www.onvif.org/ver10/schema"><Protocol>RTSP</Protocol>'
                "</Transport></StreamSetup>"
            )
            with contextlib.suppress(OnvifError):
                r = self.call(
                    media,
                    f'<GetStreamUri xmlns="http://www.onvif.org/ver10/media/wsdl">{setup}'
                    f"<ProfileToken>{escape(token)}</ProfileToken></GetStreamUri>",
                )
                item["stream_uri"] = _text(r, "Uri")
            with contextlib.suppress(OnvifError):
                r = self.call(
                    media,
                    '<GetSnapshotUri xmlns="http://www.onvif.org/ver10/media/wsdl">'
                    f"<ProfileToken>{escape(token)}</ProfileToken></GetSnapshotUri>",
                )
                item["snapshot_uri"] = _text(r, "Uri")
            out.append(item)
        if not out:
            raise OnvifError("ONVIF: de camera gaf geen profielen")
        return out


def probe(host: str, port: int, user: str, password: str) -> dict[str, Any]:
    """De profielen via ONVIF op host:port. Is daar geen ONVIF (404, verbinding geweigerd: bv.
    een Reolink op 80), dan de gebruikelijke poorten van andere merken, kort. In het antwoord
    staat de poort die werkte."""
    tried: list[int] = []
    first: OnvifError | None = None
    for p in [port, *(x for x in ONVIF_PORTS if x != port)]:
        o = Onvif(host, p, user, password, ONVIF_TIMEOUT if p == port else QUICK_TIMEOUT)
        try:
            profiles = o.profiles()
        except OnvifError as e:
            if first is None:
                first = e
                if e.kind not in WRONG_PORT:
                    raise  # camera weg of login fout: een andere poort helpt niet
            elif e.kind == "auth":
                raise OnvifError(
                    f"ONVIF gevonden op poort {p}, maar gebruiker of wachtwoord klopt niet", "auth"
                ) from e
            if p != port:
                tried.append(p)
            continue
        return {"info": o.info(), "profiles": profiles, "port": p}
    assert first is not None
    also = ", ".join(str(p) for p in tried)
    raise OnvifError(
        f"{first}. Ook op poort {also} geen ONVIF: staat ONVIF aan op de camera? (Reolink: "
        "Instellingen → Netwerk → Geavanceerd → Serverinstellingen, ONVIF en RTSP aanzetten.) Of "
        "vul het stream-adres zelf in.",
        first.kind,
    )


def resolve(cam: dict[str, Any]) -> tuple[str, str]:
    """(opname-adres, detectie-adres) met login. Zonder vast adres: via ONVIF, het gekozen profiel
    (of het eerste) om op te nemen, het tweede (de substream) om te kijken."""
    url, detect = cam["url"], cam["detect_url"]
    if not url and cam["onvif"]["host"]:
        o = cam["onvif"]
        profs = Onvif(o["host"], o["port"], cam["username"], cam["password"]).profiles()
        profs = [p for p in profs if p["stream_uri"]]
        if not profs:
            raise OnvifError("ONVIF: geen stream-adres")
        main = next((p for p in profs if p["token"] == o["profile"]), profs[0])
        url = main["stream_uri"]
        if not detect:
            sub = [p for p in profs if p is not main]
            detect = sub[0]["stream_uri"] if sub else ""
    url = with_login(url, cam["username"], cam["password"])
    detect = with_login(detect, cam["username"], cam["password"]) if detect else url
    return url, detect


PROBE = (
    '<?xml version="1.0" encoding="UTF-8"?>'
    '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
    'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
    'xmlns:dn="http://www.onvif.org/ver10/network/wsdl">'
    "<e:Header><w:MessageID>uuid:{id}</w:MessageID>"
    '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
    '<w:Action e:mustUnderstand="true">http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe'
    "</w:Action></e:Header><e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types>"
    "</d:Probe></e:Body></e:Envelope>"
)


def parse_probe_match(data: bytes) -> dict[str, Any] | None:
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        return None
    xaddrs = _text(root, "XAddrs").split()
    if not xaddrs:
        return None
    scopes = _text(root, "Scopes").split()

    def scope(kind: str) -> str:
        for s in scopes:
            if s.startswith(f"onvif://www.onvif.org/{kind}/"):
                return urllib.request.unquote(s.rsplit("/", 1)[-1])
        return ""

    first = urlsplit(xaddrs[0])
    return {
        "host": first.hostname or "",
        "port": first.port or 80,
        "xaddrs": xaddrs,
        "name": scope("name"),
        "hardware": scope("hardware"),
    }


def discover(timeout: float = 3.0) -> list[dict[str, Any]]:
    """WS-Discovery: wie op dit netwerk een ONVIF-camera is (een container heeft hiervoor
    network_mode: host nodig)."""
    found: dict[str, dict[str, Any]] = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
        s.settimeout(0.5)
        s.sendto(PROBE.format(id=uuid.uuid4()).encode(), ("239.255.255.250", 3702))
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                data, _ = s.recvfrom(65535)
            except TimeoutError:
                continue
            except OSError:
                break
            m = parse_probe_match(data)
            if m and m["host"]:
                found.setdefault(m["host"], m)
    return sorted(found.values(), key=lambda m: m["host"])


# --- een camera --------------------------------------------------------------------------------


class Worker:
    """Twee ffmpeg-processen voor één camera, elk opnieuw gestart als het stopt."""

    def __init__(self, cam: dict[str, Any], events: Events) -> None:
        self.cam = cam
        self.events = events
        self.stop = threading.Event()
        self.procs: dict[str, subprocess.Popen] = {}
        self.errors: dict[str, deque[str]] = {"record": deque(maxlen=3), "detect": deque(maxlen=3)}
        self.state: dict[str, Any] = {"motion": False, "last_frame": None, "event": None}
        self.threads: list[threading.Thread] = []
        self.urls: tuple[str, str] | None = None
        self.live = DATA / "live" / f"{cam['id']}.jpg"
        self.started = time.time()
        # De laatste fout in gewone woorden (ffmpeg of ONVIF), voor /status
        self.reason = ""

    def start(self) -> None:
        self.live.parent.mkdir(parents=True, exist_ok=True)
        (DATA / "events" / self.cam["id"]).mkdir(parents=True, exist_ok=True)
        if self.cam["mode"] != "geen":
            self.threads.append(threading.Thread(target=self._loop, args=("record",), daemon=True))
        self.threads.append(threading.Thread(target=self._loop, args=("detect",), daemon=True))
        for t in self.threads:
            t.start()

    def shutdown(self) -> None:
        self.stop.set()
        for proc in list(self.procs.values()):
            if proc.poll() is None:
                # SIGINT: ffmpeg sluit het lopende stuk netjes af
                with contextlib.suppress(OSError):
                    proc.send_signal(signal.SIGINT)
        for proc in list(self.procs.values()):
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
        for t in self.threads:
            t.join(timeout=10)
        self._end_event(time.time())

    def _urls(self) -> tuple[str, str]:
        if self.urls is None:
            self.urls = resolve(self.cam)
        return self.urls

    def _drain(self, name: str, stream, run: list[str]) -> None:
        for raw in iter(stream.readline, b""):
            line = clean_line(raw.decode("utf-8", "replace"))
            if line:
                line = hide_secrets(line, self.cam)
                self.errors[name].append(line)
                run.append(line)
                del run[:-5]

    def _stopped(self, name: str, rc: int | None, run: list[str], backoff: float) -> None:
        """Een regel in het log met de fout van ffmpeg erbij (bugfixronde 8/12 punt 11: er stond
        alleen "record gestopt (1)")."""
        line = run[-1] if run else ""
        hint = explain(" ".join(run))
        what = f"{line} ({hint})" if line and hint else line or hint or "zonder foutmelding"
        self.reason = hint or line[:200] or f"ffmpeg stopte (code {rc})"
        log(f"{self.cam['id']}: {name} gestopt ({rc}): {what}; opnieuw over {backoff:.0f} s")

    def _loop(self, name: str) -> None:
        backoff = 2.0
        while not self.stop.is_set():
            started = time.monotonic()
            try:
                url, detect = self._urls()
                if name == "record":
                    ensure_days(self.cam["id"])
                    cmd = record_cmd(url, self.cam["id"])
                else:
                    cmd = detect_cmd(detect, self.live)
                proc = subprocess.Popen(  # noqa: S603 - vaste argumenten, geen shell
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE if name == "detect" else subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    env={**os.environ, "TZ": "UTC"},
                )
            except (OSError, OnvifError, ValueError) as e:
                self.errors[name].append(str(e))
                self.reason = str(e)[:200]
                self.urls = None
                wait = min(backoff, 60)
                log(f"{self.cam['id']}: {name} start niet: {e}; opnieuw over {wait:.0f} s")
                self.stop.wait(min(backoff, 60))
                backoff = min(backoff * 2, 60)
                continue
            self.procs[name] = proc
            run: list[str] = []
            drain = threading.Thread(target=self._drain, args=(name, proc.stderr, run), daemon=True)
            drain.start()
            if name == "detect":
                self._watch(proc)
            rc = proc.wait()
            drain.join(timeout=2)
            if self.stop.is_set():
                break
            self.errors[name].append(f"ffmpeg stopte (code {rc})")
            if time.monotonic() - started > 60:
                backoff = 2.0
            else:
                # Snel weer gestopt: misschien een ander adres via ONVIF
                self.urls = None
            self._stopped(name, rc, run, backoff)
            self.stop.wait(backoff)
            backoff = min(backoff * 2, 60)
        self.procs.pop(name, None)

    def _watch(self, proc: subprocess.Popen) -> None:
        size = DETECT_W * DETECT_H
        m = self.cam["motion"]
        motion = Motion(m["percent"], m["pixel"], m["min_frames"], m["post_s"])
        assert proc.stdout is not None
        while not self.stop.is_set():
            frame = _read_exact(proc.stdout, size)
            if frame is None:
                break
            now = time.time()
            self.state["last_frame"] = now
            if not m["enabled"]:
                continue
            what, score = motion.feed(frame, now)
            if what == "start":
                eid = self.events.start(self.cam["id"], now, score)
                self.state.update(motion=True, event=eid, peak=score, snap_at=0.0)
                self._snapshot(eid)
                log(f"{self.cam['id']}: beweging ({score:.1%})")
            elif what == "update" and self.state["event"]:
                eid = self.state["event"]
                self.events.update(eid, now, score)
                if score > self.state.get("peak", 0) and now - self.state.get("snap_at", 0) > 1:
                    self.state["peak"] = score
                    self._snapshot(eid)
            elif what == "end":
                self._end_event(motion.last)
        if motion.active:
            self._end_event(motion.last)

    def _snapshot(self, eid: int) -> None:
        self.state["snap_at"] = time.time()
        with contextlib.suppress(OSError):
            shutil.copyfile(self.live, DATA / "events" / self.cam["id"] / f"{eid}.jpg")

    def _end_event(self, at: float) -> None:
        eid = self.state.get("event")
        if eid:
            self.events.update(eid, at, 0.0, done=True)
        self.state.update(motion=False, event=None)

    def status(self) -> dict[str, Any]:
        def alive(name: str) -> bool:
            p = self.procs.get(name)
            return p is not None and p.poll() is None

        try:
            live_at: float | None = self.live.stat().st_mtime
        except OSError:
            live_at = None
        now = time.time()
        frame = self.state["last_frame"]
        down = now - (frame or self.started) > DOWN_AFTER_S
        return {
            "recording": alive("record"),
            "watching": alive("detect"),
            "motion": bool(self.state["motion"]),
            "live_at": live_at,
            # Geen beeld meer sinds (het laatste beeld, ook van voor een herstart), of null
            "down_since": (frame or live_at or self.started) if down else None,
            "reason": self.reason if down else "",
            "errors": {k: list(v) for k, v in self.errors.items() if v},
        }


def _read_exact(stream, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def hide_secrets(line: str, cam: dict[str, Any]) -> str:
    if cam.get("password"):
        line = line.replace(cam["password"], "***").replace(quote(cam["password"], safe=""), "***")
    return re.sub(r"(\w+://[^:/\s]+:)[^@/\s]+@", r"\1***@", line)


class Supervisor:
    def __init__(self, store: Store, events: Events) -> None:
        self.store = store
        self.events = events
        self.workers: dict[str, tuple[str, Worker]] = {}
        self.lock = threading.Lock()

    @staticmethod
    def _key(cam: dict[str, Any]) -> str:
        skip = ("name", "notify", "visible_to_all", "brand")
        keep = {k: v for k, v in cam.items() if k not in skip}
        keep.pop("retention_days", None)
        return json.dumps(keep, sort_keys=True)

    def apply(self) -> None:
        with self.lock:
            want = {c["id"]: c for c in self.store.config["cameras"] if c["enabled"]}
            for cid in list(self.workers):
                key, worker = self.workers[cid]
                if cid not in want or self._key(want[cid]) != key:
                    log(f"{cid}: stoppen")
                    worker.shutdown()
                    del self.workers[cid]
            for cid, cam in want.items():
                if cid not in self.workers:
                    log(f"{cid}: starten ({cam['mode']})")
                    worker = Worker(cam, self.events)
                    worker.start()
                    self.workers[cid] = (self._key(cam), worker)

    def status(self, cid: str) -> dict[str, Any] | None:
        entry = self.workers.get(cid)
        return entry[1].status() if entry else None

    def shutdown(self) -> None:
        with self.lock:
            for _, worker in self.workers.values():
                worker.shutdown()
            self.workers.clear()


# --- opruimen ----------------------------------------------------------------------------------


def _unlink(path: Path) -> int:
    try:
        size = path.stat().st_size
        path.unlink()
        return size
    except OSError:
        return 0


def _drop_event_images(cam: str, ids: list[int]) -> None:
    for eid in ids:
        _unlink(DATA / "events" / cam / f"{eid}.jpg")


def prune_camera(cam: dict[str, Any], events: Events, now: float, full: bool) -> int:
    """Bewaartijd en de stand "beweging" voor één camera. Geeft de vrijgekomen bytes."""
    cid = cam["id"]
    freed = 0
    cutoff = now - cam["retention_days"] * 86400
    base = rec_dir(cid)
    pins = events.pins(cid)
    try:
        days = sorted(d for d in os.listdir(base) if DAY.match(d))
    except OSError:
        days = []
    today = day_of(now)
    for day in days:
        day_end = segment_start(day, "000000.mp4") + 86400
        if day_end <= cutoff:
            for f in (base / day).iterdir():
                span = _span(day, f) if pins and SEGMENT.match(f.name) else None
                if span and pinned(*span, pins):
                    continue  # vastgezet: blijft
                freed += _unlink(f)
            with contextlib.suppress(OSError):
                (base / day).rmdir()  # alleen als hij leeg is
            continue
        recent = day_end > now - 2 * 86400
        if cam["mode"] == "beweging" and (full or recent):
            seg_list = segments(cid, max(segment_start(day, "000000.mp4"), 0), day_end)
            seg_list = [s for s in seg_list if s["name"].startswith(day)]
            evs = events.between(cid, segment_start(day, "000000.mp4") - 600, day_end + 600)
            for s in seg_list:
                if s["end"] > now - SETTLE_S or pinned(s["start"], s["end"], pins):
                    continue
                if not any(
                    e["start"] - PAD_S < s["end"] and e["end"] + PAD_S > s["start"] for e in evs
                ):
                    freed += _unlink(base / s["name"])
        else:
            for s in segments(cid, segment_start(day, "000000.mp4"), day_end):
                if (
                    s["end"] < cutoff
                    and s["name"].startswith(day)
                    and not pinned(s["start"], s["end"], pins)
                ):
                    freed += _unlink(base / s["name"])
        if day < today:
            with contextlib.suppress(OSError):
                (base / day).rmdir()  # alleen als hij leeg is
    _drop_event_images(cid, events.older(cid, cutoff))
    return freed


def free_space(events: Events, cams: list[str], need: float = MIN_FREE) -> int:
    """De oudste stukken van alle camera's weg tot er `need` bytes vrij is. Nooit wat vastgezet
    is: staat er alleen nog vastgezet, dan zegt het log dat de schijf vol is."""
    freed = 0
    pins = {cid: events.pins(cid) for cid in cams}

    def removable(cid: str, day: str) -> list[str]:
        names = sorted(n for n in _listdir(rec_dir(cid) / day) if SEGMENT.match(n))
        if not pins[cid]:
            return names
        out = []
        for n in names:
            span = _span(day, rec_dir(cid) / day / n)
            if span and not pinned(*span, pins[cid]):
                out.append(n)
        return out

    while shutil.disk_usage(DATA).free < need:
        oldest: tuple[str, str, list[str]] | None = None
        for cid in cams:
            for day in sorted(d for d in _listdir(rec_dir(cid)) if DAY.match(d)):
                if oldest is not None and day >= oldest[1]:
                    break
                names = removable(cid, day)
                if names:
                    oldest = (cid, day, names)
                    break
        if oldest is None:
            if any(pins.values()):
                log("schijf bijna vol: alleen vastgezette opnames over (maak er los)")
            break
        cid, day, names = oldest
        # Het lopende stuk niet: dan zou de schijf leeglopen terwijl ffmpeg schrijft
        if len(names) <= 1 and day >= day_of(time.time()):
            break
        for name in names[: max(1, len(names) // 10)]:
            freed += _unlink(rec_dir(cid) / day / name)
        log(f"schijf bijna vol: oudste opnames van {cid} ({day}) weg")
    return freed


def usage(cid: str) -> int:
    total = 0
    for root, _, files in os.walk(rec_dir(cid)):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.stat(os.path.join(root, f)).st_size
    return total


class Janitor(threading.Thread):
    def __init__(self, store: Store, events: Events) -> None:
        super().__init__(daemon=True, name="huisbewaarder")
        self.store = store
        self.events = events
        self.stop = threading.Event()
        self.bytes: dict[str, int] = {}
        self.first: dict[str, float | None] = {}

    def round(self, full: bool = False) -> None:
        now = time.time()
        cams = list(self.store.config["cameras"])
        known = {c["id"] for c in cams}
        for cam in cams:
            if cam["enabled"] and cam["mode"] != "geen":
                ensure_days(cam["id"], now)
            prune_camera(cam, self.events, now, full)
        # Camera's die weg zijn: hun opnames nog ORPHAN_DAYS dagen
        with contextlib.suppress(OSError):
            for cid in os.listdir(DATA / "rec"):
                if cid not in known and CAMERA_ID.match(cid):
                    ghost = {"id": cid, "retention_days": ORPHAN_DAYS, "mode": "continu"}
                    prune_camera(ghost, self.events, now, full)
                    with contextlib.suppress(OSError):
                        (DATA / "rec" / cid).rmdir()
        all_ids = sorted(known | {d for d in _listdir(DATA / "rec") if CAMERA_ID.match(d)})
        free_space(self.events, all_ids)
        self.bytes = {cid: usage(cid) for cid in all_ids}
        self.first = {cid: first_recording(cid) for cid in all_ids}

    def run(self) -> None:
        full = True
        while not self.stop.is_set():
            try:
                self.round(full)
                full = False
            except Exception as e:  # noqa: BLE001 - de volgende ronde opnieuw
                log(f"opruimen mislukt: {e}")
            self.stop.wait(JANITOR_S)


def _listdir(p: Path) -> list[str]:
    try:
        return os.listdir(p)
    except OSError:
        return []


# --- HTTP --------------------------------------------------------------------------------------


class App:
    def __init__(self) -> None:
        DATA.mkdir(parents=True, exist_ok=True)
        self.store = Store(DATA / "config.json")
        self.events = Events(DATA / "events.db")
        self.supervisor = Supervisor(self.store, self.events)
        self.janitor = Janitor(self.store, self.events)


def _range(header: str | None, size: int) -> tuple[int, int] | None:
    m = re.match(r"^bytes=(\d*)-(\d*)$", (header or "").strip())
    if not m or size == 0:
        return None
    a, b = m.groups()
    if a == "":
        if not b:
            return None
        start, end = max(0, size - int(b)), size - 1
    else:
        start = int(a)
        end = min(size - 1, int(b)) if b else size - 1
    if start > end or start >= size:
        return None
    return start, end


def _period(q: dict[str, Any], longest: float) -> tuple[float, float]:
    """from en to (Unix-seconden) uit een vraag of body: to na from, hoogstens `longest`."""
    try:
        frm, to = float(q["from"]), float(q["to"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("from en to (Unix-seconden) nodig") from None
    if not to > frm or to - frm > longest:
        raise ValueError(f"from/to: to na from, hoogstens {int(longest // 3600)} uur")
    return frm, to


def make_handler(app: App) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = f"camera-opnemer/{VERSION}"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:  # stil, op fouten na
            pass

        # -- antwoorden --

        def _json(self, code: int, body: Any) -> None:
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _error(self, code: int, error: str, message: str) -> None:
            self._json(code, {"error": error, "message": message})

        def _file(self, path: Path, ctype: str, cache: str = "no-store") -> None:
            try:
                f = open(path, "rb")  # noqa: SIM115
            except OSError:
                self._error(404, "not_found", "Niet gevonden")
                return
            with f:
                size = os.fstat(f.fileno()).st_size
                rng = _range(self.headers.get("Range"), size)
                if self.headers.get("Range") and rng is None:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                start, end = rng if rng else (0, size - 1)
                length = max(0, end - start + 1)
                self.send_response(206 if rng else 200)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(length))
                self.send_header("Cache-Control", cache)
                if rng:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if self.command == "HEAD":
                    return
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

        def _body(self) -> Any:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                raise ValueError("te groot")
            return json.loads(self.rfile.read(n) or b"{}")

        def _authorized(self) -> bool:
            got = self.headers.get("Authorization", "")
            want = f"Bearer {TOKEN}"
            return bool(TOKEN) and hmac.compare_digest(got.encode(), want.encode())

        # -- routes --

        def do_HEAD(self) -> None:  # noqa: N802
            self.do_GET()

        def do_GET(self) -> None:  # noqa: N802
            self._route("GET")

        def do_PUT(self) -> None:  # noqa: N802
            self._route("PUT")

        def do_POST(self) -> None:  # noqa: N802
            self._route("POST")

        def do_DELETE(self) -> None:  # noqa: N802
            self._route("DELETE")

        def _route(self, method: str) -> None:
            parts = urlsplit(self.path)
            path = parts.path.rstrip("/") or "/"
            q = {k: v[0] for k, v in parse_qs(parts.query).items()}
            try:
                if path == "/health":
                    return self._json(200, {"ok": True, "version": VERSION})
                if not self._authorized():
                    return self._error(401, "unauthorized", "Token ontbreekt of klopt niet")
                self._dispatch(method, path, q)
            except ValueError as e:
                self._error(400, "invalid", str(e))
            except OnvifError as e:
                self._error(502, "onvif", str(e))
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _dispatch(self, method: str, path: str, q: dict[str, str]) -> None:
            seg = path.strip("/").split("/")
            if method == "GET" and path == "/config":
                return self._json(200, public_config(app.store.config))
            if method == "PUT" and path == "/config":
                app.store.save(self._body())
                app.supervisor.apply()
                return self._json(200, public_config(app.store.config))
            if method == "GET" and path == "/status":
                return self._json(200, self._status())
            if method == "GET" and path == "/events":
                after = int(q.get("after", "0") or 0)
                limit = max(1, min(500, int(q.get("limit", "100") or 100)))
                return self._json(
                    200, {"events": app.events.after(after, limit), "last": app.events.last_id()}
                )
            if method == "POST" and path == "/onvif/probe":
                return self._json(200, self._probe(self._body()))
            if method == "GET" and path == "/onvif/discover":
                timeout = _num(q.get("timeout"), 1, 10, 3)
                return self._json(200, {"cameras": discover(timeout)})
            if len(seg) >= 3 and seg[0] == "cameras" and method != "GET":
                cid = seg[1]
                if app.store.camera(cid) is None or not CAMERA_ID.match(cid):
                    return self._error(404, "camera_not_found", "Onbekende camera")
                return self._manage(method, cid, seg[2:])
            if len(seg) >= 3 and seg[0] == "cameras" and method == "GET":
                cid = seg[1]
                cam = app.store.camera(cid)
                if cam is None or not CAMERA_ID.match(cid):
                    return self._error(404, "camera_not_found", "Onbekende camera")
                if seg[2:] == ["live.jpg"]:
                    return self._file(DATA / "live" / f"{cid}.jpg", "image/jpeg")
                if seg[2:] == ["timeline"]:
                    frm = float(q.get("from", "0"))
                    to = float(q.get("to", str(time.time())))
                    if to - frm > 3 * 86400 or to <= frm:
                        raise ValueError("from/to: hoogstens 3 dagen")
                    return self._json(
                        200,
                        {
                            "segments": segments(cid, frm, to),
                            "events": app.events.between(cid, frm, to),
                            "pins": app.events.pins(cid, frm, to),
                        },
                    )
                if seg[2:] == ["hours"]:
                    rows = hours(cid, app.events)
                    return self._json(
                        200,
                        {
                            "hours": rows,
                            "bytes": sum(r["bytes"] for r in rows),
                            "pins": app.events.pins(cid),
                            "retention_days": cam["retention_days"],
                        },
                    )
                if seg[2:] == ["clip.mp4"]:
                    frm, to = _period(q, CLIP_MAX_S)
                    return self._clip(cid, frm, to)
                if (
                    len(seg) == 5
                    and seg[2] == "segments"
                    and DAY.match(seg[3])
                    and SEGMENT.match(seg[4])
                ):
                    return self._file(
                        rec_dir(cid) / seg[3] / seg[4], "video/mp4", "private, max-age=60"
                    )
                if len(seg) == 4 and seg[2] == "events" and re.match(r"^\d+\.jpg$", seg[3]):
                    return self._file(
                        DATA / "events" / cid / seg[3], "image/jpeg", "private, max-age=3600"
                    )
            self._error(404, "not_found", "Niet gevonden")

        def _manage(self, method: str, cid: str, rest: list[str]) -> None:
            """Vastzetten, losmaken en verwijderen (de app laat dat alleen beheerders doen)."""
            if method == "POST" and rest == ["pins"]:
                body = self._body()
                if not isinstance(body, dict):
                    raise ValueError("object nodig")
                frm, to = _period(body, PIN_MAX_S)
                note = str(body.get("note") or "").strip()[:200]
                return self._json(200, app.events.pin(cid, frm, to, note, time.time()))
            if method == "DELETE" and len(rest) == 2 and rest[0] == "pins" and rest[1].isdigit():
                if not app.events.unpin(cid, int(rest[1])):
                    return self._error(404, "pin_not_found", "Niet vastgezet")
                return self._json(200, {"ok": True})
            if method == "POST" and rest == ["delete"]:
                body = self._body()
                if not isinstance(body, dict):
                    raise ValueError("object nodig")
                frm, to = _period(body, CLIP_MAX_S * 31)
                out = delete_range(cid, frm, to, app.events, time.time())
                # Wat de camera inneemt meteen bijwerken (niet pas bij de volgende ronde)
                app.janitor.bytes[cid] = usage(cid)
                log(f"{cid}: {out['deleted']} stukken verwijderd ({out['pinned']} vastgezet)")
                return self._json(200, out)
            self._error(404, "not_found", "Niet gevonden")

        def _clip(self, cid: str, frm: float, to: float) -> None:
            """De stukken die [frm, to) raken als één mp4: één stuk rechtstreeks (met Range),
            meer stukken achter elkaar met ffmpeg (zonder hercoderen), gestreamd."""
            parts = segments(cid, frm, to)
            if not parts:
                return self._error(404, "no_recording", "Geen opnames in dat stuk")
            if len(parts) == 1:
                return self._file(rec_dir(cid) / parts[0]["name"], "video/mp4", "no-store")
            if self.command == "HEAD":
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            (DATA / "tmp").mkdir(exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", dir=DATA / "tmp", suffix=".txt", delete=False, encoding="utf-8"
            ) as f:
                for part in parts:
                    f.write(f"file '{(rec_dir(cid) / part['name']).as_posix()}'\n")
            listing = Path(f.name)
            proc = subprocess.Popen(
                [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin",
                 "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy",
                 "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
                 "-f", "mp4", "pipe:1"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            )  # fmt: skip
            try:
                assert proc.stdout is not None
                chunk = proc.stdout.read1(256 * 1024)
                if not chunk:
                    proc.wait(timeout=10)
                    log(f"{cid}: clip maken mislukt ({proc.returncode})")
                    return self._error(502, "clip_failed", "De clip maken lukte niet")
                # Zonder lengte vooraf: het antwoord eindigt als de verbinding sluit
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while chunk:
                    self.wfile.write(chunk)
                    chunk = proc.stdout.read1(256 * 1024)
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()
                with contextlib.suppress(OSError):
                    listing.unlink()

        def _status(self) -> dict[str, Any]:
            disk = shutil.disk_usage(DATA)
            cams = {}
            for c in app.store.config["cameras"]:
                cams[c["id"]] = {
                    **(app.supervisor.status(c["id"]) or {"recording": False, "watching": False}),
                    "bytes": app.janitor.bytes.get(c["id"], 0),
                    "first": app.janitor.first.get(c["id"]),
                }
            return {
                "version": VERSION,
                "now": time.time(),
                "segment_s": SEGMENT_S,
                "disk": {"total": disk.total, "free": disk.free, "min_free": int(MIN_FREE)},
                "cameras": cams,
            }

        def _probe(self, body: Any) -> dict[str, Any]:
            if not isinstance(body, dict):
                raise ValueError("object nodig")
            user = str(body.get("username", ""))
            password = str(body.get("password", ""))
            cam = app.store.camera(str(body.get("camera", "")))
            if cam and not password:
                password = cam["password"]
                user = user or cam["username"]
            host = str(body.get("host", "")).strip()
            if not host or not re.match(r"^[A-Za-z0-9.\-:\[\]]+$", host):
                raise ValueError("host: een IP-adres of naam nodig")
            port = int(_num(body.get("port"), 1, 65535, 80))
            return probe(host, port, user, password)

    return Handler


def main() -> None:
    if not TOKEN or len(TOKEN) < 16:
        sys.exit("CAMERA_TOKEN ontbreekt of is korter dan 16 tekens")
    if shutil.which(FFMPEG) is None:
        sys.exit(f"{FFMPEG} niet gevonden")
    app = App()
    app.supervisor.apply()
    app.janitor.start()
    server = ThreadingHTTPServer((BIND, PORT), make_handler(app))
    server.daemon_threads = True

    def stop(*_: Any) -> None:
        log("stoppen")
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log(f"camera-opnemer {VERSION} op {BIND}:{PORT}, opslag {DATA}")
    try:
        server.serve_forever()
    finally:
        app.janitor.stop.set()
        app.supervisor.shutdown()
        log("gestopt")


if __name__ == "__main__":
    main()
