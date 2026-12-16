"""De motor achter Vertalen. Instellingen in de tabel setting, rij `tools_translate` (geen
migratie):

    {"url": "http://192.168.1.50:5000", "key": <geheim of null>}

De sleutel (api_key van LibreTranslate, als die er een vraagt) is versleuteld zoals die van TMDB
(`seal`, naam `translate.key`) en staat nooit in een antwoord.

LibreTranslate-API: GET /languages -> [{code, name, targets}], POST /translate {q: [..], source,
target, format, api_key} -> {translatedText: [..], detectedLanguage?}. Een lijst q geeft een lijst
terug, in dezelfde volgorde.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.media.providers.secrets import seal, unseal
from app.models import Setting

SETTING = "tools_translate"
SECRET = "translate.key"
TIMEOUT = httpx.Timeout(120.0, connect=10.0)
# Zoveel tekens per verzoek aan de motor (LibreTranslate heeft vaak een grens per verzoek)
BATCH_CHARS = 4000


class Stats:
    """Tellers voor /metrics (backlog-tools punt 118): verzoeken en tekens per soort (text of
    file), mislukt per soort en foutcode. Alleen in dit proces, sinds de start."""

    def __init__(self) -> None:
        self.requests: dict[str, int] = {}
        self.chars: dict[str, int] = {}
        self.failed: dict[tuple[str, str], int] = {}

    def ok(self, kind: str, chars: int) -> None:
        self.requests[kind] = self.requests.get(kind, 0) + 1
        self.chars[kind] = self.chars.get(kind, 0) + chars

    def fail(self, kind: str, code: str) -> None:
        self.failed[(kind, code)] = self.failed.get((kind, code), 0) + 1


STATS = Stats()


class EngineError(Exception):
    """De motor is niet ingesteld, niet bereikbaar of gaf een fout."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Conf:
    url: str | None
    key: str | None


async def raw(session: AsyncSession) -> dict[str, Any]:
    row = await session.get(Setting, SETTING)
    return dict(row.value) if row is not None and isinstance(row.value, dict) else {}


async def load(session: AsyncSession, settings: Settings) -> Conf:
    value = await raw(session)
    url = value.get("url") if isinstance(value.get("url"), str) and value.get("url") else None
    return Conf(url=url, key=unseal(settings, SECRET, value.get("key")))


async def save(
    session: AsyncSession, settings: Settings, url: str | None, key: str | None, keep_key: bool
) -> None:
    old = await raw(session)
    value: dict[str, Any] = {"url": url or None}
    if keep_key:
        value["key"] = old.get("key")
    else:
        value["key"] = seal(settings, SECRET, key) if key else None
    row = await session.get(Setting, SETTING)
    if row is None:
        session.add(Setting(key=SETTING, value=value))
    else:
        row.value = value
    await session.commit()


def valid_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


class Libre:
    """Een server met de API van LibreTranslate."""

    def __init__(self, conf: Conf, client: httpx.AsyncClient | None = None):
        if not conf.url:
            raise EngineError("translate_off")
        self.base = conf.url.rstrip("/")
        self.key = conf.key
        self.client = client

    async def _call(self, method: str, path: str, **kw) -> Any:
        own = self.client is None
        client = self.client or httpx.AsyncClient(timeout=TIMEOUT)
        try:
            resp = await client.request(method, f"{self.base}{path}", **kw)
        except httpx.HTTPError:
            raise EngineError("translate_unreachable") from None
        finally:
            if own:
                await client.aclose()
        if resp.status_code >= 400:
            try:
                detail = str(resp.json().get("error", ""))[:200]
            except ValueError:
                detail = ""
            raise EngineError("translate_failed", detail)
        try:
            return resp.json()
        except ValueError:
            raise EngineError("translate_failed") from None

    async def languages(self) -> list[dict[str, Any]]:
        data = await self._call("GET", "/languages")
        out = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and isinstance(item.get("code"), str):
                out.append(
                    {
                        "code": item["code"],
                        "name": str(item.get("name") or item["code"]),
                        "targets": [t for t in item.get("targets") or [] if isinstance(t, str)],
                    }
                )
        return out

    async def translate(
        self, texts: list[str], source: str, target: str, fmt: str = "text"
    ) -> tuple[list[str], str | None]:
        """Elke tekst vertaald, in dezelfde volgorde; en de herkende taal bij source auto."""
        out: list[str] = []
        detected: str | None = None
        for batch in _batches(texts):
            body: dict[str, Any] = {"q": batch, "source": source, "target": target, "format": fmt}
            if self.key:
                body["api_key"] = self.key
            data = await self._call("POST", "/translate", json=body)
            got = data.get("translatedText") if isinstance(data, dict) else None
            if isinstance(got, str):
                got = [got]
            if not isinstance(got, list) or len(got) != len(batch):
                raise EngineError("translate_failed")
            out.extend(str(x) for x in got)
            dl = data.get("detectedLanguage")
            if detected is None and dl:
                first = dl[0] if isinstance(dl, list) and dl else dl
                if isinstance(first, dict) and isinstance(first.get("language"), str):
                    detected = first["language"]
        return out, detected


def pick(settings: Settings, conf: Conf) -> Any:
    """De motor voor dit verzoek: de eigen (plugin vertalen-lokaal) als die aan staat en klaar
    is, anders LibreTranslate. Pas hier geïmporteerd: uit = geen import."""
    from app import plugins  # noqa: PLC0415

    if plugins.on("vertalen-lokaal"):
        from app.translate import local  # noqa: PLC0415

        if local.ready(settings):
            return local.Local(settings)
    return Libre(conf)


def local_info(settings: Settings) -> dict[str, Any] | None:
    """Voor de beheerder: de stand van de eigen motor, of None als de plugin uit staat."""
    from app import plugins  # noqa: PLC0415

    if not plugins.on("vertalen-lokaal"):
        return None
    from app import vertaal  # noqa: PLC0415
    from app.translate import local, local_fetch  # noqa: PLC0415

    status = local_fetch.read_status(settings)
    return {
        "ready": local.ready(settings),
        "pairs": sorted(f"{a}-{b}" for a, b in local.installed_pairs(settings)),
        "state": str(status.get("state") or "wacht"),
        # In de taal van de app (de router zet vertaal.taal)
        "error": vertaal.here(str(status.get("error") or "")) or "",
    }


def _batches(texts: list[str]) -> list[list[str]]:
    batches: list[list[str]] = []
    cur: list[str] = []
    size = 0
    for t in texts:
        if cur and size + len(t) > BATCH_CHARS:
            batches.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += len(t)
    if cur:
        batches.append(cur)
    return batches
