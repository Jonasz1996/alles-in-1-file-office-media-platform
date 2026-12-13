"""Usenet voor Boeken (Jonas 13-12: "mag je erbij zetten"): SABnzbd of NZBGet als downloader,
zoals qBittorrent voor torrents. De NZB's komen van Prowlarr (de usenet-sites die daar staan);
de downloader haalt het NZB-adres zelf op.

- **Instellingen** in de tabel setting, rij `boeken_usenet` (geen migratie):
  `{"client": "sabnzbd"|"nzbget", "url", "key" (SABnzbd, versleuteld), "username", "password"
  (NZBGet, versleuteld), "category": "boeken", "remote_path": "/downloads/complete"}`.
  De sleutel en het wachtwoord gaan versleuteld (`media.providers.secrets.seal`) en komen nooit
  terug naar de browser of in een log.
- **Een download** heet `boek-<id van de grab>` (zoals de tag bij qBittorrent): zo vindt de ronde
  hem terug in de wachtrij en de geschiedenis van de downloader.
- **Waar de bestanden staan**: de downloader zet ze in zijn eigen map (`remote_path`, bv.
  `/downloads/complete/boeken/boek-…`); het platform ziet die map als `<data>/import/usenet`
  (een gedeelde map, zoals bij qBittorrent). `local_path` vertaalt het ene naar het andere.

Fouten zijn `UsenetError` met een vaste reden.
"""

from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.media.providers.secrets import seal, unseal
from app.models import Setting

SETTING = "boeken_usenet"
CLIENTS = ("sabnzbd", "nzbget")
TIMEOUT = httpx.Timeout(20.0, connect=8.0)
MAX_BODY = 8 * 1024 * 1024
PREFIX = "boek-"


class UsenetError(Exception):
    """Een vaste reden, nooit de sleutel of het wachtwoord."""


@dataclass(frozen=True)
class UsenetConf:
    client: str
    url: str
    key: str = ""
    username: str = ""
    password: str = ""
    category: str = "boeken"
    remote_path: str = ""


@dataclass(frozen=True)
class Job:
    """Een download bij de downloader."""

    id: str  # nzo_id (SABnzbd) of NZBID (NZBGet)
    name: str
    state: str  # downloading | done | failed
    progress: float
    path: str | None  # de map met de bestanden (klaar), op de machine van de downloader
    reason: str | None = None
    speed: int | None = None
    eta: int | None = None


def name_of(grab_id: uuid.UUID) -> str:
    return f"{PREFIX}{grab_id}"


def check_base(url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query:
        raise UsenetError("ongeldig adres van de downloader")
    return url.strip().rstrip("/")


def staging_root(settings: Settings) -> Path:
    """Waar het platform de map van de downloader ziet."""
    return Path(settings.data_dir) / "import" / "usenet"


def local_path(settings: Settings, conf: UsenetConf, remote: str | None) -> Path | None:
    """De map van een klare download zoals het platform hem ziet, of None als hij erbuiten valt
    (dan kan het platform er niet bij). Zonder remote_path: alleen de laatste mappen tellen."""
    if not remote:
        return None
    root = staging_root(settings)
    clean = PurePosixPath(remote.replace("\\", "/"))
    base = PurePosixPath(conf.remote_path.replace("\\", "/")) if conf.remote_path else None
    if base is not None:
        try:
            rel = clean.relative_to(base)
        except ValueError:
            return None
    else:
        rel = (
            PurePosixPath(*clean.parts[-2:]) if len(clean.parts) >= 2 else PurePosixPath(clean.name)
        )
    if any(p in ("..", "") for p in rel.parts):
        return None
    out = root.joinpath(*rel.parts)
    try:
        out.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return out


# --- instellingen --------------------------------------------------------------------------------


async def load(session: AsyncSession, settings: Settings) -> UsenetConf | None:
    row = await session.get(Setting, SETTING)
    d = row.value if row is not None and isinstance(row.value, dict) else {}
    client = d.get("client")
    if client not in CLIENTS or not isinstance(d.get("url"), str):
        return None
    key = unseal(settings, "boeken.usenet.key", d.get("key")) or ""
    password = unseal(settings, "boeken.usenet.pw", d.get("password")) or ""
    if client == "sabnzbd" and not key:
        return None
    return UsenetConf(
        client=client,
        url=d["url"],
        key=key,
        username=str(d.get("username") or ""),
        password=password,
        category=str(d.get("category") or "boeken"),
        remote_path=str(d.get("remote_path") or ""),
    )


async def view(session: AsyncSession, settings: Settings) -> dict[str, Any]:
    """Voor de browser: zonder sleutel of wachtwoord, alleen of ze er zijn."""
    row = await session.get(Setting, SETTING)
    d = row.value if row is not None and isinstance(row.value, dict) else {}
    return {
        "client": d.get("client") if d.get("client") in CLIENTS else None,
        "url": d.get("url") or "",
        "username": d.get("username") or "",
        "category": d.get("category") or "boeken",
        "remote_path": d.get("remote_path") or "",
        "key_set": bool(unseal(settings, "boeken.usenet.key", d.get("key"))),
        "password_set": bool(unseal(settings, "boeken.usenet.pw", d.get("password"))),
    }


async def store(
    session: AsyncSession,
    settings: Settings,
    *,
    client: str | None,
    url: str = "",
    key: str | None = None,
    username: str = "",
    password: str | None = None,
    category: str = "boeken",
    remote_path: str = "",
) -> None:
    """Bewaren; key/password None = het oude houden, "" = wissen. client None = usenet uit."""
    row = await session.get(Setting, SETTING)
    old = row.value if row is not None and isinstance(row.value, dict) else {}
    if client is None:
        value: dict[str, Any] = {}
    else:
        value = {
            "client": client,
            "url": check_base(url),
            "username": username.strip()[:200],
            "category": (category.strip() or "boeken")[:60],
            "remote_path": remote_path.strip()[:500],
            "key": old.get("key")
            if key is None
            else (seal(settings, "boeken.usenet.key", key) if key else None),
            "password": old.get("password")
            if password is None
            else (seal(settings, "boeken.usenet.pw", password) if password else None),
        }
    if row is None:
        session.add(Setting(key=SETTING, value=value))
    else:
        row.value = value
    await session.commit()


# --- de downloaders ------------------------------------------------------------------------------


def transport() -> httpx.AsyncBaseTransport | None:
    """Tests vervangen deze functie."""
    return None


def http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=transport(), timeout=TIMEOUT, trust_env=False)


def _json(resp: httpx.Response) -> Any:
    if resp.status_code in (401, 403):
        raise UsenetError("de downloader weigert de sleutel of het wachtwoord")
    if resp.status_code >= 300:
        raise UsenetError(f"de downloader antwoordt {resp.status_code}")
    if len(resp.content) > MAX_BODY:
        raise UsenetError("antwoord van de downloader te groot")
    try:
        return resp.json()
    except ValueError as exc:
        raise UsenetError("de downloader geeft geen geldig antwoord") from exc


class Sab:
    """SABnzbd: /api?mode=…&apikey=…&output=json."""

    def __init__(self, client: httpx.AsyncClient, conf: UsenetConf):
        self._client = client
        self._conf = conf
        self._base = check_base(conf.url)

    async def _call(self, **params: Any) -> Any:
        params = {**params, "apikey": self._conf.key, "output": "json"}
        try:
            resp = await self._client.get(
                self._base + "/api", params=params, follow_redirects=False
            )
        except httpx.TimeoutException as exc:
            raise UsenetError("SABnzbd antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise UsenetError("SABnzbd is niet bereikbaar") from exc
        data = _json(resp)
        if isinstance(data, dict) and data.get("status") is False:
            if "api key" in str(data.get("error", "")).lower():
                raise UsenetError("SABnzbd weigert de API-sleutel")
            raise UsenetError("SABnzbd geeft een fout")
        return data

    async def version(self) -> str:
        data = await self._call(mode="version")
        return str(data.get("version", "")) if isinstance(data, dict) else ""

    async def add(self, url: str, name: str) -> str:
        data = await self._call(mode="addurl", name=url, nzbname=name, cat=self._conf.category)
        ids = data.get("nzo_ids") if isinstance(data, dict) else None
        if not ids:
            raise UsenetError("SABnzbd nam de download niet aan")
        return str(ids[0])

    async def jobs(self) -> list[Job]:
        out: list[Job] = []
        queue = await self._call(mode="queue", limit=500)
        for slot in (
            (queue.get("queue") or {}).get("slots") or [] if isinstance(queue, dict) else []
        ):
            if not isinstance(slot, dict):
                continue
            try:
                pct = float(slot.get("percentage") or 0) / 100
            except (TypeError, ValueError):
                pct = 0.0
            out.append(
                Job(
                    id=str(slot.get("nzo_id", "")),
                    name=str(slot.get("filename", "")),
                    state="downloading",
                    progress=max(0.0, min(1.0, pct)),
                    path=None,
                    eta=_seconds(slot.get("timeleft")),
                )
            )
        history = await self._call(mode="history", limit=500, category=self._conf.category)
        for slot in (
            (history.get("history") or {}).get("slots") or [] if isinstance(history, dict) else []
        ):
            if not isinstance(slot, dict):
                continue
            status = str(slot.get("status", ""))
            if status == "Completed":
                state = "done"
            elif status == "Failed":
                state = "failed"
            else:
                state = "downloading"  # uitpakken, controleren, …
            out.append(
                Job(
                    id=str(slot.get("nzo_id", "")),
                    name=str(slot.get("name", "")),
                    state=state,
                    progress=1.0 if state == "done" else 0.99,
                    path=str(slot["storage"]) if isinstance(slot.get("storage"), str) else None,
                    reason=str(slot.get("fail_message") or "")[:200] or None,
                )
            )
        return out

    async def remove(self, job: Job, files: bool) -> None:
        where = "queue" if job.state == "downloading" and job.path is None else "history"
        await self._call(mode=where, name="delete", value=job.id, del_files=1 if files else 0)


class NzbGet:
    """NZBGet: JSON-RPC op /jsonrpc met Basic-auth."""

    def __init__(self, client: httpx.AsyncClient, conf: UsenetConf):
        self._client = client
        self._conf = conf
        self._base = check_base(conf.url)

    async def _call(self, method: str, *params: Any) -> Any:
        auth = base64.b64encode(f"{self._conf.username}:{self._conf.password}".encode()).decode()
        try:
            resp = await self._client.post(
                self._base + "/jsonrpc",
                json={"method": method, "params": list(params), "id": 1},
                headers={"Authorization": f"Basic {auth}"},
                follow_redirects=False,
            )
        except httpx.TimeoutException as exc:
            raise UsenetError("NZBGet antwoordt niet op tijd") from exc
        except httpx.HTTPError as exc:
            raise UsenetError("NZBGet is niet bereikbaar") from exc
        data = _json(resp)
        if not isinstance(data, dict) or data.get("error"):
            raise UsenetError("NZBGet geeft een fout")
        return data.get("result")

    async def version(self) -> str:
        return str(await self._call("version") or "")

    async def add(self, url: str, name: str) -> str:
        # append(NZBFilename, Content (een adres mag), Category, Priority, AddToTop, AddPaused,
        # DupeKey, DupeScore, DupeMode, PPParameters)
        result = await self._call(
            "append", f"{name}.nzb", url, self._conf.category, 0, False, False, "", 0, "SCORE", []
        )
        if not isinstance(result, int) or result <= 0:
            raise UsenetError("NZBGet nam de download niet aan")
        return str(result)

    async def jobs(self) -> list[Job]:
        out: list[Job] = []
        for g in await self._call("listgroups", 0) or []:
            if not isinstance(g, dict):
                continue
            total = float(g.get("FileSizeMB") or 0)
            left = float(g.get("RemainingSizeMB") or 0)
            out.append(
                Job(
                    id=str(g.get("NZBID", "")),
                    name=str(g.get("NZBName", "")),
                    state="downloading",
                    progress=max(0.0, min(1.0, 1 - left / total)) if total else 0.0,
                    path=None,
                )
            )
        for h in await self._call("history", False) or []:
            if not isinstance(h, dict):
                continue
            status = str(h.get("Status", ""))
            state = "done" if status.startswith("SUCCESS") else "failed"
            if status.startswith(("WARNING",)):
                state = "done"
            out.append(
                Job(
                    id=str(h.get("NZBID", "")),
                    name=str(h.get("Name") or h.get("NZBName") or ""),
                    state=state,
                    progress=1.0 if state == "done" else 0.99,
                    path=str(h.get("FinalDir") or h.get("DestDir") or "") or None,
                    reason=status[:200] if state == "failed" else None,
                )
            )
        return out

    async def remove(self, job: Job, files: bool) -> None:
        command = (
            "GroupFinalDelete"
            if job.path is None and job.state == "downloading"
            else ("HistoryFinalDelete" if files else "HistoryDelete")
        )
        await self._call("editqueue", command, "", [int(job.id)] if job.id.isdigit() else [])


def downloader(client: httpx.AsyncClient, conf: UsenetConf) -> Sab | NzbGet:
    return Sab(client, conf) if conf.client == "sabnzbd" else NzbGet(client, conf)


def _seconds(value: Any) -> int | None:
    """ "0:12:34" → 754."""
    if not isinstance(value, str):
        return None
    try:
        parts = [int(p) for p in value.split(":")]
    except ValueError:
        return None
    total = 0
    for p in parts:
        total = total * 60 + p
    return total
