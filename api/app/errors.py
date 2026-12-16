"""Fouten van de API, elk met een vaste code.

Elke fout heeft dezelfde vorm:

    {"detail": {"message": "<Nederlandse tekst>", "code": "<code>", "params": {...}}}

params is er alleen als de tekst iets invult (een naam, een aantal, een tijdstip). In het
Nederlands toont de web-app de tekst van de server; in een andere taal vertaalt hij op code,
met de params ingevuld (web/src/i18n/errors/*.ts). Elke code staat daar in precies één
catalogus; tests/test_error_catalog.py controleert dat.

Een ongeldig verzoek (validatie door FastAPI) krijgt code invalid_input met het eerste veld
dat niet klopt en waarom, plus de volledige lijst van pydantic (explain is de Engelse uitleg
achter "Invalid input"; installatietest 14/12):

    {"detail": {"message": "Ongeldige invoer bij 'name': dit veld is verplicht",
                "code": "invalid_input",
                "params": {"field": "body.name",
                           "explain": " for \"name\": this field is required"},
                "errors": [...]}}

Komt de eerste fout uit een eigen validator (een ValueError met een Nederlandse tekst, zoals
"Kleur moet leeg zijn of zoals #1d5fd1"), dan is die tekst de message; de code blijft
invalid_input, zodat een andere taal terugvalt op "Invalid input".

Vraagt de client Engels (Accept-Language begint met en; de web-app stuurt zijn eigen taal mee),
dan is de message de Engelse tekst van die code uit app/errors_en.json, een kopie van de
catalogi van de web-app (scripts/errors_en.py; online-test 13/12: curl en andere clients kregen
altijd Nederlands). De code en de params blijven gelijk.

Bulkacties geven per item een ItemResult: gelukt (ok, met het resultaat in node) of mislukt,
met dezelfde codes als de losse endpoints, en params als de tekst iets invult.
"""

import json
import re
import uuid
from functools import cache
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

INVALID_INPUT = "Ongeldige invoer"
EN_FILE = Path(__file__).with_name("errors_en.json")


@cache
def english_texts() -> dict[str, str]:
    try:
        return json.loads(EN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def wants_english(request: Request) -> bool:
    """De eerste taal van Accept-Language (de hoogste q) is Engels."""
    best, best_q = "", -1.0
    for part in request.headers.get("accept-language", "").split(","):
        tag, _, rest = part.strip().partition(";")
        q = 1.0
        if rest.strip().startswith("q="):
            try:
                q = float(rest.strip()[2:])
            except ValueError:
                q = 0.0
        if tag and q > best_q:
            best, best_q = tag.lower(), q
    return best == "en" or best.startswith("en-")


def _fill(text: str, params: dict[str, Any]) -> str:
    def one(m: re.Match[str]) -> str:
        value = params.get(m.group(1))
        return m.group(0) if value is None else str(value)

    return re.sub(r"\{(\w+)\}", one, text)


# Voor wie buiten een request een Engelse tekst op code vult (nas/vfs.py)
fill = _fill


def localized(request: Request, detail: Any) -> Any:
    """detail met de Engelse message als de client Engels vraagt en de code die kent."""
    if not isinstance(detail, dict) or not wants_english(request):
        return detail
    text = english_texts().get(str(detail.get("code") or ""))
    if not text:
        return detail
    params = detail.get("params") if isinstance(detail.get("params"), dict) else {}
    # invalid_input: welk veld en waarom staat in explain (zie invalid_input hieronder)
    explain = params.get("explain") if detail.get("code") == "invalid_input" else None
    tail = explain if isinstance(explain, str) else ""
    return {**detail, "message": _fill(text, params) + tail}


async def http_error(request: Request, exc: StarletteHTTPException):
    """FastAPI's eigen afhandeling, met de message in de taal van de client."""
    if isinstance(exc.detail, dict):
        exc = HTTPException(exc.status_code, localized(request, exc.detail), headers=exc.headers)
    return await http_exception_handler(request, exc)


def fail(
    status: int, code: str, message: str, *, headers: dict[str, str] | None = None, **params: Any
) -> HTTPException:
    """De fout om te raisen: `raise errors.fail(404, "not_found", "Niet gevonden")`."""
    detail: dict[str, Any] = {"message": message, "code": code}
    if params:
        detail["params"] = params
    return HTTPException(status, detail, headers=headers)


class ItemResult(BaseModel):
    """De uitkomst van een bulkactie voor één id."""

    id: uuid.UUID
    ok: bool
    code: str | None = None
    message: str | None = None
    params: dict[str, Any] | None = None
    node: Any = None


def item_fail(id: uuid.UUID, code: str, message: str, **params: Any) -> ItemResult:
    return ItemResult(id=id, ok=False, code=code, message=message, params=params or None)


def item_of(id: uuid.UUID, error: HTTPException) -> ItemResult:
    """Een fout van een los endpoint (zie fail) als resultaat voor één item."""
    detail = error.detail if isinstance(error.detail, dict) else {}
    return ItemResult(
        id=id,
        ok=False,
        code=str(detail.get("code") or "error"),
        message=str(detail.get("message") or error.detail),
        params=detail.get("params") or None,
    )


def message_of(error: HTTPException) -> str:
    detail = error.detail
    return str(detail.get("message", "")) if isinstance(detail, dict) else str(detail)


def _field(location: Any) -> str:
    return ".".join(str(part) for part in location or ())


def _own_message(raw: list) -> str | None:
    """De tekst van een eigen validator (ValueError) als die de eerste fout is."""
    if not raw or raw[0].get("type") != "value_error":
        return None
    error = (raw[0].get("ctx") or {}).get("error")
    return str(error) if isinstance(error, ValueError) and str(error) else None


def _name(location: Any) -> str:
    """Het veld zoals een mens het leest: het laatste stuk van loc dat geen index is."""
    for part in reversed(list(location or ())):
        if isinstance(part, str) and part not in ("body", "query", "path", "header", "cookie"):
            return part
    return ""


def _reason(error: dict) -> tuple[str, str]:
    """Waarom het veld niet klopt, in het Nederlands en in het Engels (installatietest 14/12:
    een e-mailadres op .test gaf alleen "Ongeldige invoer")."""
    kind = str(error.get("type") or "")
    ctx = error.get("ctx") or {}
    msg = str(error.get("msg") or "")
    if kind == "missing":
        return "dit veld is verplicht", "this field is required"
    if kind in ("string_too_short", "too_short"):
        n = ctx.get("min_length")
        return f"minstens {n} tekens", f"at least {n} characters"
    if kind in ("string_too_long", "too_long"):
        n = ctx.get("max_length")
        return f"hooguit {n} tekens", f"at most {n} characters"
    if kind == "string_pattern_mismatch":
        return "heeft niet de juiste vorm", "does not have the expected format"
    if kind in ("greater_than_equal", "greater_than"):
        n = ctx.get("ge", ctx.get("gt"))
        return f"moet minstens {n} zijn", f"must be at least {n}"
    if kind in ("less_than_equal", "less_than"):
        n = ctx.get("le", ctx.get("lt"))
        return f"mag hooguit {n} zijn", f"must be at most {n}"
    if kind == "literal_error":
        expected = ctx.get("expected")
        return f"moet een van deze zijn: {expected}", f"must be one of {expected}"
    if msg.startswith("value is not a valid email address"):
        why = str(ctx.get("reason") or "")
        if "special-use or reserved" in why:
            return (
                "geen geldig e-mailadres: het domein na de @ is gereserveerd (zoals .test, .local"
                " of .invalid); gebruik een echt domein",
                "not a valid email address: the domain after the @ is reserved (like .test,"
                " .local or .invalid); use a real domain",
            )
        return "geen geldig e-mailadres", f"not a valid email address{': ' + why if why else ''}"
    return "ongeldige waarde", msg[:200] or "invalid value"


async def invalid_input(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 voor een verzoek dat niet door de validatie komt, in de vorm van fail().

    Zonder `input`: pydantic zet de afgewezen waarde erin, en dat kan een wachtwoord of de
    sleutel van TMDB zijn (een te lange in PUT /api/v1/admin/media/tmdb; Keuze 40: de sleutel
    komt nooit terug in een antwoord). Niemand leest hem (fase 5, golf 5)."""
    raw = list(exc.errors())
    found = [{k: v for k, v in e.items() if k != "input"} for e in jsonable_encoder(raw)]
    first = found[0] if found else {}
    own_text = _own_message(raw)
    name = _name(first.get("loc"))
    message, explain = INVALID_INPUT, ""
    if own_text:
        message = own_text
        explain = f' for "{name}"' if name else ""
    elif name:
        nl, en = _reason(raw[0])
        message = f"{INVALID_INPUT} bij '{name}': {nl}"
        explain = f' for "{name}": {en}'
    detail = {
        "message": message,
        "code": "invalid_input",
        # explain: de Engelse uitleg achter "Invalid input" (web/src/i18n/errors/common.ts)
        "params": {"field": _field(first.get("loc")), "explain": explain},
        "errors": found,
    }
    own = own_text is not None
    if not own:
        detail = localized(request, detail)
    return JSONResponse(status_code=422, content={"detail": detail})


def database_down_types() -> tuple[type[BaseException], ...]:
    """De fouten waarachter een database kan zitten die even weg is (bugfixronde 8/12 punt 3),
    voor app.add_exception_handler. Niet elke OSError: een download waarvan de client wegvalt,
    moet zijn eigen fout houden."""
    from sqlalchemy.exc import DBAPIError

    from app.db import DatabaseUnavailable

    return (DBAPIError, DatabaseUnavailable)


async def database_down(request: Request, exc: Exception) -> JSONResponse:
    """503 met een duidelijke melding als de database even niet te bereiken is, ook na de
    herkansingen bij het verbinden (app/db.py); elke andere fout gaat door naar de gewone 500
    (met traceback in het log)."""
    from app import db

    if not db.unavailable(exc):
        raise exc
    db.log.warning(
        "%s %s: database niet bereikbaar (%s: %s)",
        request.method,
        request.url.path,
        type(exc).__name__,
        exc,
    )
    error = fail(503, "db_unavailable", db.UNAVAILABLE, headers={"Retry-After": "5"})
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": localized(request, error.detail)},
        headers=error.headers,
    )
