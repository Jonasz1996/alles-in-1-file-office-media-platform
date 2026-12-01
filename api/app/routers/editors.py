"""De editors in de browser als plugins (docs/plugins.md): Video monteren (FilmCraft) en Tekenen
(VectorCraft). Elk een plugin met download: de server haalt de web-build bij het installeren op
(vaste versie, sha256; app/plugins/catalog.py) naar data_dir/plugins/<id>/<versie>. Deze module
wordt pas geïmporteerd als de plugin aan staat (app/plugins/runtime.py).

Een statische site van derden, in een iframe van de web-app op dezelfde origin (dat moet: de
pagina en de editor praten met postMessage, web/src/tools/video en tools/vector). Hun index.html
heeft inline scripts en stijlen en laadt WebAssembly: daarom een eigen, ruimere CSP, alleen onder
/editors/. Geen verbindingen naar buiten (connect-src 'self'), en alleen in een frame van onszelf.
"""

from __future__ import annotations

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app import errors, plugins
from app.config import Settings, get_settings
from app.db import Session

# Een bestand met de hash van de build in zijn naam (vector: app-4fcc8b2396f911d4_bg.wasm; de
# opstarter van PhotoCraft heeft er 15)
EDITOR_HASHED = re.compile(r".*-[0-9a-f]{15,16}(_bg|_loader)?\.(wasm|js)")
EDITOR_CSP = (
    "default-src 'self'; script-src 'self' 'unsafe-inline' 'wasm-unsafe-eval'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; "
    "font-src 'self' data:; connect-src 'self' blob: data:; worker-src 'self' blob:; "
    "object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'self'"
)


def _router(kind: str, plugin_id: str) -> APIRouter:
    router = APIRouter()

    @router.api_route(
        f"/editors/{kind}/{{path:path}}", methods=["GET", "HEAD"], include_in_schema=False
    )
    async def editor_file(
        path: str,
        request: Request,
        session: Session,
        settings: Annotated[Settings, Depends(get_settings)],
    ):
        """Een bestand van de editor; de map zelf geeft index.html. Aan, maar de bestanden zijn
        er niet (nog bezig, of weggehaald): 404 editor_missing."""
        from app.main import IMMUTABLE, _web_file  # pas hier: de kern importeert ons niet

        state = (await plugins.read(session)).get(plugin_id) or {}
        root = plugins.asset_dir(settings, plugin_id, state.get("version") or "-")
        if root is None or not (root / "index.html").is_file():
            raise errors.fail(404, "editor_missing", "Deze editor is niet geïnstalleerd")
        root = root.resolve()
        rel = path or "index.html"
        candidate = (root / rel).resolve()
        # PhotoCraft 0.23.1: de glue in app/ laadt ./snippets/… naast zichzelf (app/snippets/),
        # maar de zip heeft die map alleen bovenaan. Zonder dit blijft hij op "Loading PhotoCraft…"
        # hangen (404 op app/snippets/eframe-…/inline0.js). Dan die van bovenaan
        if not candidate.is_file() and "/snippets/" in f"/{rel}":
            rel = "snippets/" + rel.split("snippets/", 1)[1]
            candidate = (root / rel).resolve()
        if (
            not candidate.is_relative_to(root)
            or not candidate.is_file()
            or candidate.name.endswith((".gz", ".br"))
        ):
            raise errors.fail(404, "not_found", "Niet gevonden")
        response = _web_file(request, candidate, rel)
        response.headers["Content-Security-Policy"] = EDITOR_CSP
        response.headers["X-Frame-Options"] = "SAMEORIGIN"  # anders DENY (SECURITY_HEADERS)
        # De glue en de wasm laadt index.html met ?v=<build> (video) of met de hash in de naam
        # (vector): die mogen voor altijd in de cache
        hashed = candidate.suffix in (".wasm", ".js") and (
            "v" in request.query_params or EDITOR_HASHED.fullmatch(candidate.name) is not None
        )
        response.headers["Cache-Control"] = IMMUTABLE if hashed else "no-cache"
        return response

    return router


video = _router("video", "video-edit")
vector = _router("vector", "vector-edit")
# De andere editors (docs/tools.md, "De andere editors")
word = _router("word", "doc-edit")
sheet = _router("sheet", "sheet-edit")
slides = _router("slides", "slides-edit")
pdf = _router("pdf", "pdf-edit")
photo = _router("photo", "photo-edit")
layout = _router("layout", "layout-edit")
effects = _router("effects", "effects-edit")
raw = _router("raw", "raw-edit")
audio = _router("audio", "audio-edit")
cad = _router("cad", "cad-edit")
ui = _router("ui", "ui-design")
material = _router("material", "material-edit")
texture = _router("texture", "texture-paint")
