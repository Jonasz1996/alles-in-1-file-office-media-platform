"""De torrentsites van Prowlarr beheren vanuit /beheer (zonder de eigen pagina van Prowlarr op
poort 9696).

Alles gaat via de API van Prowlarr (`/api/v1/indexer`):

- `listing()`: de torrentsites met aan/uit en of Prowlarr ze tijdelijk uitzette na fouten
  (`/api/v1/indexerstatus`).
- `definitions(query)`: wat je kunt toevoegen (`/api/v1/indexer/schema`, honderden sites; een uur
  in het geheugen per adres van Prowlarr), alleen torrents.
- `fields_of(obj)` en `apply(obj, values)`: de instellingen van een site als eenvoudige velden. Een
  geheim veld (wachtwoord, API-sleutel, cookie) gaat nooit terug naar de browser: alleen of het
  ingevuld is. Leeg laten bij bewaren houdt de oude waarde.
- `add`, `update`, `test`, `test_all`, `remove`.

Prowlarr test een site zelf bij toevoegen en bewaren; lukt dat niet, dan geeft hij een 400 met
zijn redenen (`ProwlarrInvalid`) en wordt er niets bewaard.
"""

from __future__ import annotations

import copy
import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.arr import prowlarr
from app.arr.prowlarr import ProwlarrError, call

SCHEMA_TTL_S = 3600
SCHEMA_MAX_BODY = 64 * 1024 * 1024  # de lijst van alle sites is groot (±10 MB)
SCHEMA_TIMEOUT = httpx.Timeout(60.0, connect=5.0)
# De soorten velden die we kunnen tonen; de rest blijft zoals Prowlarr hem geeft
EDITABLE = frozenset({"textbox", "password", "number", "checkbox", "select", "textarea", "url"})
SECRET_PRIVACY = frozenset({"password", "apikey"})
MASK = "********"

_schema_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


@dataclass(frozen=True)
class Site:
    id: int
    name: str
    definition: str
    enable: bool
    privacy: str
    failing: bool
    failing_until: str | None


@dataclass(frozen=True)
class Definition:
    key: str
    name: str
    description: str
    language: str
    privacy: str


def _key(obj: dict[str, Any]) -> str:
    return str(obj.get("definitionName") or obj.get("implementation") or "")


def _torrent(obj: object) -> bool:
    return isinstance(obj, dict) and str(obj.get("protocol", "")).lower() == "torrent"


async def listing(client: httpx.AsyncClient, base: str, key: str) -> list[Site]:
    raw = await call(client, base, key, "GET", "/api/v1/indexer")
    if not isinstance(raw, list):
        raise ProwlarrError("Prowlarr geeft geen geldige lijst")
    try:
        status = await call(client, base, key, "GET", "/api/v1/indexerstatus")
    except ProwlarrError:
        status = []
    failing = {
        int(s["indexerId"]): s.get("disabledTill")
        for s in (status if isinstance(status, list) else [])
        if isinstance(s, dict) and isinstance(s.get("indexerId"), int)
    }
    out: list[Site] = []
    for item in raw:
        if not _torrent(item):
            continue
        try:
            site_id = int(item["id"])
        except (KeyError, TypeError, ValueError):
            continue
        out.append(
            Site(
                id=site_id,
                name=str(item.get("name", ""))[:200],
                definition=_key(item)[:200],
                enable=bool(item.get("enable", False)),
                privacy=str(item.get("privacy", "")),
                failing=site_id in failing,
                failing_until=str(failing[site_id]) if failing.get(site_id) else None,
            )
        )
    return sorted(out, key=lambda s: s.name.lower())


async def schema(client: httpx.AsyncClient, base: str, key: str) -> list[dict[str, Any]]:
    """Alle torrentsites die Prowlarr kent (volledige objecten), een uur bewaard."""
    base = prowlarr.check_base(base)
    hit = _schema_cache.get(base)
    if hit is not None and time.monotonic() - hit[0] < SCHEMA_TTL_S:
        return hit[1]
    raw = await call(
        client,
        base,
        key,
        "GET",
        "/api/v1/indexer/schema",
        wait=SCHEMA_TIMEOUT,
        max_body=SCHEMA_MAX_BODY,
    )
    if not isinstance(raw, list):
        raise ProwlarrError("Prowlarr geeft geen geldige lijst")
    found = [item for item in raw if _torrent(item) and _key(item)]
    _schema_cache[base] = (time.monotonic(), found)
    return found


def describe(obj: dict[str, Any]) -> Definition:
    return Definition(
        key=_key(obj)[:200],
        name=str(obj.get("name") or _key(obj))[:200],
        description=str(obj.get("description") or "")[:500],
        language=str(obj.get("language") or "")[:20],
        privacy=str(obj.get("privacy") or ""),
    )


def search_definitions(
    all_defs: list[dict[str, Any]], query: str, limit: int = 50
) -> list[Definition]:
    q = query.strip().lower()
    out = [
        describe(d)
        for d in all_defs
        if not q
        or q in str(d.get("name", "")).lower()
        or q in _key(d).lower()
        or q in str(d.get("description", "")).lower()
    ]
    out.sort(key=lambda d: (not d.name.lower().startswith(q), d.name.lower()))
    return out[:limit]


def find_definition(all_defs: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    for item in all_defs:
        if _key(item) == key:
            return item
    return None


def _secret(field: dict[str, Any]) -> bool:
    return (
        str(field.get("privacy", "")).lower() in SECRET_PRIVACY
        or str(field.get("type", "")).lower() == "password"
    )


def fields_of(obj: dict[str, Any]) -> list[dict[str, Any]]:
    """De velden van een site voor het formulier; geheimen alleen als 'ingevuld of niet'."""
    out: list[dict[str, Any]] = []
    for field in obj.get("fields") or []:
        if not isinstance(field, dict) or not field.get("name"):
            continue
        if str(field.get("hidden", "")).lower() == "hidden":
            continue
        kind = str(field.get("type", "textbox")).lower()
        if kind not in EDITABLE and kind != "info":
            continue
        secret = _secret(field)
        value = field.get("value")
        options = [
            {"value": o.get("value"), "name": str(o.get("name", o.get("value")))[:200]}
            for o in (field.get("selectOptions") or [])
            if isinstance(o, dict)
        ]
        out.append(
            {
                "name": str(field["name"])[:200],
                "label": str(field.get("label") or field["name"])[:200],
                "help": str(field.get("helpText") or "")[:1000] or None,
                "type": kind,
                "secret": secret,
                "value": None if secret else value,
                "is_set": bool(value) and value != MASK if secret else value not in (None, ""),
                "advanced": bool(field.get("advanced", False)),
                "options": options,
            }
        )
    return out


def _coerce(field: dict[str, Any], value: Any) -> Any:
    kind = str(field.get("type", "textbox")).lower()
    if kind == "checkbox":
        return bool(value)
    if kind == "number":
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ProwlarrError(f"{field.get('label') or field['name']}: geen getal") from None
        return int(number) if number.is_integer() else number
    if kind == "select":
        allowed = [o.get("value") for o in field.get("selectOptions") or [] if isinstance(o, dict)]
        for option in allowed:
            if option == value or str(option) == str(value):
                return option
        raise ProwlarrError(f"{field.get('label') or field['name']}: geen geldige keuze")
    return "" if value is None else str(value)[:10_000]


def apply(obj: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """Een kopie van obj met de nieuwe waarden; een leeg geheim houdt de oude waarde. Onbekende
    namen tellen niet."""
    out = copy.deepcopy(obj)
    for field in out.get("fields") or []:
        if not isinstance(field, dict) or field.get("name") not in values:
            continue
        kind = str(field.get("type", "textbox")).lower()
        if kind not in EDITABLE:
            continue
        value = values[field["name"]]
        if _secret(field) and value in (None, ""):
            continue
        field["value"] = _coerce(field, value)
    return out


async def _profile_id(client: httpx.AsyncClient, base: str, key: str) -> int:
    raw = await call(client, base, key, "GET", "/api/v1/appprofile")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and isinstance(item.get("id"), int):
                return item["id"]
    return 1


async def get(client: httpx.AsyncClient, base: str, key: str, site_id: int) -> dict[str, Any]:
    raw = await call(client, base, key, "GET", f"/api/v1/indexer/{int(site_id)}")
    if not _torrent(raw):
        raise ProwlarrError("Prowlarr kent dit niet (meer)")
    return raw  # type: ignore[return-value]


async def add(
    client: httpx.AsyncClient,
    base: str,
    key: str,
    definition: str,
    values: dict[str, Any],
    name: str | None = None,
) -> Site:
    template = find_definition(await schema(client, base, key), definition)
    if template is None:
        raise ProwlarrError("Prowlarr kent deze site niet")
    obj = apply(template, values)
    obj.pop("id", None)
    obj["name"] = (name or obj.get("name") or definition)[:200]
    obj["enable"] = True
    obj["appProfileId"] = await _profile_id(client, base, key)
    obj.setdefault("priority", 25)
    raw = await call(client, base, key, "POST", "/api/v1/indexer", json=obj)
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), int):
        raise ProwlarrError("Prowlarr geeft geen geldig antwoord")
    return Site(
        id=raw["id"],
        name=str(raw.get("name", ""))[:200],
        definition=_key(raw),
        enable=bool(raw.get("enable", True)),
        privacy=str(raw.get("privacy", "")),
        failing=False,
        failing_until=None,
    )


async def update(
    client: httpx.AsyncClient,
    base: str,
    key: str,
    site_id: int,
    *,
    values: dict[str, Any] | None = None,
    name: str | None = None,
    enable: bool | None = None,
) -> None:
    obj = apply(await get(client, base, key, site_id), values or {})
    if name:
        obj["name"] = name[:200]
    if enable is not None:
        obj["enable"] = enable
    await call(client, base, key, "PUT", f"/api/v1/indexer/{int(site_id)}", json=obj)


async def test(client: httpx.AsyncClient, base: str, key: str, site_id: int) -> None:
    """Gelukt: niets; mislukt: ProwlarrInvalid met de redenen van Prowlarr."""
    obj = await get(client, base, key, site_id)
    await call(client, base, key, "POST", "/api/v1/indexer/test", json=obj, wait=SCHEMA_TIMEOUT)


async def test_all(client: httpx.AsyncClient, base: str, key: str) -> dict[int, list[str]]:
    """{id: []} gelukt, {id: [redenen]} mislukt, voor elke site die aan staat."""
    out: dict[int, list[str]] = {}
    for site in await listing(client, base, key):
        if not site.enable:
            continue
        try:
            await test(client, base, key, site.id)
            out[site.id] = []
        except prowlarr.ProwlarrInvalid as exc:
            out[site.id] = exc.reasons or [str(exc)]
        except ProwlarrError as exc:
            out[site.id] = [str(exc)]
    return out


async def remove(client: httpx.AsyncClient, base: str, key: str, site_id: int) -> None:
    await call(client, base, key, "DELETE", f"/api/v1/indexer/{int(site_id)}")
