"""Een grens aan de body van de tools-routes, vóór de router hem leest.

FastAPI (python-multipart) zet een upload eerst helemaal op schijf en roept pas dan de route
aan; de grens in de route (bijv. 500 MB bij de PDF-tools) komt dus te laat om een upload van
50 GB tegen te houden. Deze middleware weigert meteen met 413 too_large: op Content-Length als
die er is, anders telt ze de bytes terwijl ze binnenkomen (chunked) en stopt ze daar.

De grenzen zijn die van de routes plus 1 MB voor de multipart-koppen en de andere velden.

Daarnaast krijgt elk antwoord van de tools dat geen JSON is (een PDF, een SVG, een zip, een
afbeelding) `Content-Security-Policy: sandbox`, zoals downloads uit Bestanden: opent iemand
zo'n resultaat rechtstreeks, dan draait er geen script op de oorsprong van het platform.
"""

from __future__ import annotations

import json

MB = 1024 * 1024
PREFIX = "/api/v1/tools/"
LIMITS = (  # langste voorvoegsel eerst
    ("/api/v1/tools/pdf/", 501 * MB),  # pdf_tools.MAX_BYTES
    ("/api/v1/tools/convert/", 201 * MB),  # convert_tools.MAX_BYTES
    ("/api/v1/tools/media/", 4097 * MB),  # media_convert.MAX_UPLOAD
    ("/api/v1/tools/ocr", 51 * MB),  # ocr_tools.MAX_BYTES
    ("/api/v1/tools/translate", 51 * MB),  # translate.MAX_PDF (docx 20 MB, tekst 2 MB)
)
DEFAULT = 1 * MB  # snelkoppelingen, QR, archieven (alleen JSON)


def limit_for(path: str) -> int | None:
    if not path.startswith(PREFIX):
        return None
    for prefix, limit in LIMITS:
        if path.startswith(prefix):
            return limit
    return DEFAULT


def _body(limit: int) -> bytes:
    most = f"{limit // MB} MB"
    return json.dumps(
        {"detail": {"message": f"Te groot (hooguit {most})", "code": "too_large"}}
    ).encode()


def _sandboxed(start: dict) -> dict:
    """Een antwoord dat geen JSON is: CSP sandbox erbij (tenzij de route zelf een CSP zet)."""
    headers = list(start.get("headers") or [])
    names = {k.lower() for k, _ in headers}
    kind = dict((k.lower(), v) for k, v in headers).get(b"content-type", b"")
    if b"content-security-policy" in names or kind.startswith(b"application/json"):
        return start
    return {**start, "headers": [*headers, (b"content-security-policy", b"sandbox")]}


class ToolsBodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        limit = limit_for(scope["path"]) if scope["type"] == "http" else None
        if limit is None:
            return await self.app(scope, receive, send)

        async def refuse():
            body = _body(limit)
            await send(
                {
                    "type": "http.response.start",
                    "status": 413,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(body)).encode()),
                        (b"connection", b"close"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})

        length = dict(scope.get("headers") or []).get(b"content-length")
        if length is not None:
            try:
                too_big = int(length) > limit
            except ValueError:
                too_big = True
            if too_big:
                return await refuse()

        seen = 0
        refused = False

        async def counted():
            nonlocal seen, refused
            if refused:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                seen += len(message.get("body", b""))
                if seen > limit:
                    refused = True
                    await refuse()
                    return {"type": "http.disconnect"}  # de route ziet een afgebroken upload
            return message

        async def guarded_send(message):
            if refused:  # na onze 413 stuurt de route niets meer
                return
            if message["type"] == "http.response.start":
                message = _sandboxed(message)
            await send(message)

        await self.app(scope, counted, guarded_send)
