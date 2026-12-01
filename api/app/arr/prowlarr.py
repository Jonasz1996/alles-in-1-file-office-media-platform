"""Prowlarr als bronnenbrug (keuze van Jonas, 17-11-2026).

Prowlarr draait in een eigen container naast de app. De beheerder voegt daar de torrentsites
toe; de app vraagt Prowlarr alleen welke er zijn (`indexers`, GET `/api/v1/indexer` met de kop
`X-Api-Key`) en zoekt daarna per site via het Torznab-adres dat Prowlarr ervoor geeft
(`torznab_base(base, id)` = `<base>/<id>/api`, met dezelfde API-sleutel). Zo blijft het zoeken
in `torznab.py`, dat ook zonder Prowlarr werkt.

Alleen sites die aan staan en torrents doen (geen usenet, keuze van 16-11-2026). Fouten zijn
`ProwlarrError` met een vaste reden; de sleutel komt nooit in een fout of log.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

TIMEOUT = httpx.Timeout(15.0, connect=5.0)
MAX_BODY = 4 * 1024 * 1024


class ProwlarrError(Exception):
    """Een vaste reden, nooit de sleutel."""


@dataclass(frozen=True)
class Indexer:
    id: int
    name: str
    privacy: str  # public, semiPrivate, private


def check_base(base: str) -> str:
    parts = urlsplit(base)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.query:
        raise ProwlarrError("ongeldig adres van Prowlarr")
    return base.rstrip("/")


def torznab_base(base: str, indexer_id: int) -> str:
    return f"{check_base(base)}/{int(indexer_id)}/api"


async def indexers(client: httpx.AsyncClient, base: str, api_key: str) -> list[Indexer]:
    url = check_base(base) + "/api/v1/indexer"
    try:
        resp = await client.get(
            url, headers={"X-Api-Key": api_key}, timeout=TIMEOUT, follow_redirects=False
        )
    except httpx.TimeoutException as exc:
        raise ProwlarrError("Prowlarr antwoordt niet op tijd") from exc
    except httpx.HTTPError as exc:
        raise ProwlarrError("Prowlarr is niet bereikbaar") from exc
    if resp.status_code in (401, 403):
        raise ProwlarrError("Prowlarr weigert de API-sleutel")
    if resp.status_code != 200:
        raise ProwlarrError(f"Prowlarr antwoordt {resp.status_code}")
    if len(resp.content) > MAX_BODY:
        raise ProwlarrError("antwoord van Prowlarr te groot")
    try:
        raw = resp.json()
    except ValueError as exc:
        raise ProwlarrError("Prowlarr geeft geen geldige lijst") from exc
    if not isinstance(raw, list):
        raise ProwlarrError("Prowlarr geeft geen geldige lijst")
    found: list[Indexer] = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("enable", False):
            continue
        if str(item.get("protocol", "")).lower() != "torrent":
            continue
        try:
            found.append(
                Indexer(
                    id=int(item["id"]),
                    name=str(item.get("name", ""))[:200],
                    privacy=str(item.get("privacy", "")),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return sorted(found, key=lambda i: i.name.lower())


# --- de rest van de API (de pagina Torrents en de torrentsites op /beheer) -------------------


class ProwlarrInvalid(ProwlarrError):
    """Prowlarr weigert wat we vragen (400): de redenen van Prowlarr zelf, voor de beheerder.
    Daar staat nooit onze sleutel in (Prowlarr kent die alleen als kop)."""

    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons)[:500] or "Prowlarr weigert dit")
        self.reasons = reasons


def _reasons(resp: httpx.Response) -> list[str]:
    """De meldingen uit een 400 van Prowlarr: een lijst van {propertyName, errorMessage}."""
    try:
        raw = resp.json()
    except ValueError:
        return []
    items = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
    out: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = item.get("errorMessage") or item.get("message") or item.get("description")
        if isinstance(text, str) and text.strip():
            out.append(text.strip()[:300])
    return out[:5]


async def call(
    client: httpx.AsyncClient,
    base: str,
    api_key: str,
    method: str,
    path: str,
    *,
    json: object = None,
    params: dict[str, object] | None = None,
    wait: httpx.Timeout = TIMEOUT,
    max_body: int = MAX_BODY,
) -> object:
    """Eén aanroep van de API van Prowlarr (`/api/v1/...`); geeft de JSON (None bij 204/leeg).
    Fouten zijn `ProwlarrError` met een vaste reden, of `ProwlarrInvalid` bij een 400."""
    url = check_base(base) + path
    try:
        resp = await client.request(
            method,
            url,
            headers={"X-Api-Key": api_key},
            json=json,
            params=params,
            timeout=wait,
            follow_redirects=False,
        )
    except httpx.TimeoutException as exc:
        raise ProwlarrError("Prowlarr antwoordt niet op tijd") from exc
    except httpx.HTTPError as exc:
        raise ProwlarrError("Prowlarr is niet bereikbaar") from exc
    if resp.status_code in (401, 403):
        raise ProwlarrError("Prowlarr weigert de API-sleutel")
    if resp.status_code == 400:
        raise ProwlarrInvalid(_reasons(resp))
    if resp.status_code == 404:
        raise ProwlarrError("Prowlarr kent dit niet (meer)")
    if resp.status_code >= 300:
        raise ProwlarrError(f"Prowlarr antwoordt {resp.status_code}")
    if len(resp.content) > max_body:
        raise ProwlarrError("antwoord van Prowlarr te groot")
    if not resp.content.strip():
        return None
    try:
        return resp.json()
    except ValueError as exc:
        raise ProwlarrError("Prowlarr geeft geen geldig antwoord") from exc
