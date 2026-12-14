"""De Content-Disposition van een download, op één plek (backlog-tools punt 101).

`filename="..."` is ASCII voor oude clients: geen aanhalingstekens, backslashes (een escape in
een quoted-string), stuurtekens of vraagtekens; `filename*` (RFC 5987) draagt de echte naam
in UTF-8. Stuurtekens gaan er ook daar uit, en een te lange naam wordt ingekort met behoud
van de extensie.
"""

from __future__ import annotations

import re
from urllib.parse import quote

MAX_NAME = 200
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def clean_name(name: str, fallback: str = "download") -> str:
    """De naam zonder pad, stuurtekens of lege rest; hooguit MAX_NAME tekens."""
    name = _CONTROL.sub("", name.replace("\\", "/").rsplit("/", 1)[-1]).strip() or fallback
    if len(name) > MAX_NAME:
        stem, dot, ext = name.rpartition(".")
        keep = f".{ext}" if dot and stem and len(ext) <= 10 else ""
        name = name[: MAX_NAME - len(keep)] + keep
    return name


def attachment(name: str, fallback: str = "download") -> str:
    name = clean_name(name, fallback)
    ascii_name = name.encode("ascii", "replace").decode()
    ascii_name = re.sub(r'["\\?]', "_", ascii_name)
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"
