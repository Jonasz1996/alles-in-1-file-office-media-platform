"""Nextcloud Cookbook overnemen en terug exporteren (plugin thuis-recepten, docs/thuis.md).

Cookbook bewaart elk recept als map in de bestanden van de gebruiker: `Recipes/<naam>/` met
`recipe.json` (een schema.org-Recipe) en `full.jpg` (plus `thumb.jpg`, `thumb16.jpg`). Wie zijn
Nextcloud-bestanden al naar het platform haalde (Nextcloud-import of WebDAV), heeft die mappen
dus al in Bestanden: overnemen leest ze daar (`from_folder`), zonder dat Nextcloud nog moet
draaien. Draait Cookbook nog wel, dan kan het ook via zijn API (`from_nextcloud`, adres +
gebruiker + app-wachtwoord): /index.php/apps/cookbook/api/v1/recipes en per recept
/recipes/{id} en /recipes/{id}/image?size=full.

Opnieuw overnemen zet niets dubbel: elk recept onthoudt zijn Cookbook-id (source cookbook:…),
uit een map en via de API hetzelfde. De foto komt in de map van het recept (Thuis/Recepten/
<naam>/foto.jpg) en wordt de foto van het recept.

Exporteren (`export_zip`) maakt het omgekeerde: een zip met per recept een map met recipe.json
en full.jpg, die Cookbook (en Mealie, Tandoor) weer kan inlezen.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import uuid
import zipfile
from typing import Any

import anyio
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HomeItem, Node, User
from app.storage import BlobStore
from app.thuis import kinds as K
from app.thuis import recepten as R
from app.thuis import store

log = logging.getLogger("platform.thuis")

MAX_JSON = 2 * 1024 * 1024
MAX_PHOTO = 20 * 1024 * 1024
MAX_RECIPES = 3000
TIMEOUT = 30.0
API = "/index.php/apps/cookbook/api/v1"
PHOTOS = ("full.jpg", "full.jpeg", "full.png", "full.webp")


class CookbookError(RuntimeError):
    pass


def source_of(doc: dict[str, Any], fallback: str) -> str:
    rid = str(doc.get("id") or doc.get("recipe_id") or "").strip()
    key = rid if rid else hashlib.sha1(fallback.encode()).hexdigest()[:20]
    return f"cookbook:{key[:100]}"


async def _sources(session: AsyncSession, user_id: uuid.UUID) -> set[str]:
    rows = await session.scalars(
        select(HomeItem.source).where(
            HomeItem.user_id == user_id,
            HomeItem.kind == "recipe",
            HomeItem.source.like("cookbook:%"),
        )
    )
    return {s for s in rows.all() if s}


async def _read(settings: Any, node: Node, limit: int) -> bytes | None:
    if not node.blob_id or node.size > limit:
        return None
    path = BlobStore(settings.blob_dir).path(node.blob_id)
    try:
        return await anyio.Path(path).read_bytes()
    except OSError:
        return None


async def _children(session: AsyncSession, parent_id: uuid.UUID) -> list[Node]:
    rows = await session.scalars(
        select(Node)
        .where(Node.parent_id == parent_id, Node.deleted_at.is_(None))
        .order_by(Node.name)
    )
    return list(rows.all())


async def _add(
    session: AsyncSession,
    settings: Any,
    user: User,
    doc: dict[str, Any],
    source: str,
    photo: tuple[bytes, str] | None,
) -> HomeItem:
    found = R.recipe_data(doc)
    data = found["data"]
    i = await store.create(session, user.id, "recipe", found["title"], data, source=source)
    if photo is not None:
        content, ext = photo
        folder = await store.folder_of(session, user, i)
        node = await store.save_file(session, settings, user, folder, f"foto.{ext}", content)
        i.data = {**(i.data or {}), "foto": str(node.id)}
        await session.commit()
    return i


def _parse_doc(raw: bytes) -> dict[str, Any] | None:
    try:
        doc = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) else None


def _ext(name: str) -> str:
    ext = name.rsplit(".", 1)[-1].lower()
    return "jpg" if ext == "jpeg" else ext


async def from_folder(
    session: AsyncSession, settings: Any, user: User, folder_id: uuid.UUID, photos: bool = True
) -> dict[str, int]:
    """Recepten uit een map van Cookbook in Bestanden: de map zelf als er een recipe.json in
    staat, anders elke map erin (zoals Recipes/<naam>/recipe.json)."""
    top = await session.get(Node, folder_id)
    if top is None or top.owner_id != user.id or top.kind != "dir" or top.deleted_at:
        raise CookbookError("Die map bestaat niet of is niet van jou")
    stats = {"recipes": 0, "photos": 0, "skipped": 0}
    seen = await _sources(session, user.id)
    kids = await _children(session, top.id)
    folders = (
        [top]
        if any(n.name == "recipe.json" for n in kids)
        else [n for n in kids if n.kind == "dir"]
    )
    for folder in folders[:MAX_RECIPES]:
        files = {n.name.lower(): n for n in await _children(session, folder.id) if n.kind == "file"}
        j = files.get("recipe.json")
        if j is None:
            continue
        raw = await _read(settings, j, MAX_JSON)
        doc = _parse_doc(raw) if raw else None
        if doc is None or not R._is_recipe({"@type": doc.get("@type", "Recipe")}):
            stats["skipped"] += 1
            continue
        doc.setdefault("name", folder.name)
        source = source_of(doc, f"{folder.name}")
        if source in seen:
            stats["skipped"] += 1
            continue
        photo = None
        if photos:
            p = next((files[n] for n in PHOTOS if n in files), None)
            content = await _read(settings, p, MAX_PHOTO) if p is not None else None
            if content:
                photo = (content, _ext(p.name))
        try:
            await _add(session, settings, user, doc, source, photo)
        except K.Invalid:
            stats["skipped"] += 1
            continue
        seen.add(source)
        stats["recipes"] += 1
        stats["photos"] += 1 if photo else 0
    return stats


def _base(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    if not url.lower().startswith(("http://", "https://")):
        raise CookbookError("Geef het adres met http:// of https://")
    for tail in (API, "/apps/cookbook", "/index.php"):
        url = url.removesuffix(tail).rstrip("/")
    return url


async def from_nextcloud(
    session: AsyncSession,
    settings: Any,
    user: User,
    url: str,
    username: str,
    password: str,
    photos: bool = True,
) -> dict[str, int]:
    """Recepten via de API van Cookbook (Basic-auth met gebruiker + app-wachtwoord)."""
    base = _base(url) + API
    stats = {"recipes": 0, "photos": 0, "skipped": 0}
    seen = await _sources(session, user.id)
    async with httpx.AsyncClient(
        timeout=TIMEOUT, auth=(username, password), headers={"OCS-APIRequest": "true"}
    ) as client:
        try:
            r = await client.get(f"{base}/recipes")
        except httpx.HTTPError as e:
            raise CookbookError(f"Nextcloud niet bereikbaar: {type(e).__name__}") from None
        if r.status_code == 401:
            raise CookbookError("Gebruiker of app-wachtwoord klopt niet")
        if r.status_code == 404:
            raise CookbookError("Geen Cookbook op dit adres")
        if r.status_code >= 400:
            raise CookbookError(f"Nextcloud gaf {r.status_code}")
        try:
            listing = r.json()
        except ValueError:
            raise CookbookError("Geen Cookbook op dit adres") from None
        for stub in listing[:MAX_RECIPES] if isinstance(listing, list) else []:
            rid = stub.get("recipe_id") or stub.get("id") if isinstance(stub, dict) else None
            if not rid:
                continue
            source = source_of({"id": rid}, str(rid))
            if source in seen:
                stats["skipped"] += 1
                continue
            one = await client.get(f"{base}/recipes/{rid}")
            doc = None
            if one.status_code == 200 and len(one.content) <= MAX_JSON:
                try:
                    doc = one.json()
                except ValueError:
                    doc = None
            if not isinstance(doc, dict):
                stats["skipped"] += 1
                continue
            doc.setdefault("name", stub.get("name"))
            photo = None
            if photos:
                img = await client.get(f"{base}/recipes/{rid}/image", params={"size": "full"})
                kind = img.headers.get("content-type", "").split(";")[0]
                if img.status_code == 200 and kind.startswith("image/") and img.content:
                    if len(img.content) <= MAX_PHOTO:
                        ext = {"image/png": "png", "image/webp": "webp"}.get(kind, "jpg")
                        photo = (img.content, ext)
            try:
                await _add(session, settings, user, doc, source, photo)
            except K.Invalid:
                stats["skipped"] += 1
                continue
            seen.add(source)
            stats["recipes"] += 1
            stats["photos"] += 1 if photo else 0
    return stats


async def export_zip(session: AsyncSession, settings: Any, user: User) -> bytes:
    """Alle recepten als zip in de vorm van Cookbook: <naam>/recipe.json (+ full.jpg)."""
    rows = await store.items(session, user.id, ("recipe",))
    buf = io.BytesIO()
    used: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i in rows:
            name = store.safe_name(i.title)
            n = 2
            while name.lower() in used:
                name = f"{store.safe_name(i.title)} ({n})"
                n += 1
            used.add(name.lower())
            data = dict(i.data or {})
            image = ""
            foto = data.get("foto")
            if foto:
                try:
                    node = await session.get(Node, uuid.UUID(str(foto)))
                except ValueError:
                    node = None
                if node is not None and node.owner_id == user.id and not node.deleted_at:
                    content = await _read(settings, node, MAX_PHOTO)
                    if content:
                        z.writestr(f"{name}/full.jpg", content)
                        image = "full.jpg"
            doc = R.to_schema(i.title, data, image)
            doc["id"] = str(i.id)
            doc["dateCreated"] = store.aware(i.created_at).isoformat()
            doc["dateModified"] = store.aware(i.updated_at).isoformat()
            z.writestr(f"{name}/recipe.json", json.dumps(doc, ensure_ascii=False, indent=2))
    return buf.getvalue()
