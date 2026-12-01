"""`opts` van de zware tools (backlog-tools punt 103): diep geneste JSON gaf 500 (RecursionError),
nu 422 invalid_input, voor elke route die opts leest."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.toolopts import MAX_DEPTH, depth, parse_opts

pytestmark = pytest.mark.anyio

DEEP = "[" * 200_000 + "]" * 200_000


def test_parse_opts():
    assert parse_opts(None) == {} and parse_opts("") == {}
    assert parse_opts('{"a": [1, {"b": 2}]}') == {"a": [1, {"b": 2}]}
    for bad in (
        "[]",
        "1",
        "kapot",
        DEEP,
        "{" + '"a":[' * (MAX_DEPTH + 1) + "]" * (MAX_DEPTH + 1) + "}",
    ):
        with pytest.raises(ValueError):
            parse_opts(bad)


def test_diepte():
    assert depth(1) == 0 and depth({}) == 1 and depth({"a": [[]]}) == 3
    deep: list = []
    for _ in range(10_000):
        deep = [deep]
    assert depth(deep) == 10_001


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize(
    ("route", "field"),
    [
        ("/api/v1/tools/pdf/merge", "files"),
        ("/api/v1/tools/convert/image", "file"),
        ("/api/v1/tools/convert/favicon", "file"),
        ("/api/v1/tools/convert/collage", "files"),
        ("/api/v1/tools/convert/animate", "files"),
    ],
)
async def test_diepe_opts_geven_422(client, admin, route, field):
    jonas, _ = admin
    png = _png()
    files = [(field, ("a.png", png, "image/png"))]
    if field == "files":
        files.append((field, ("b.png", png, "image/png")))
    r = await client.post(route, files=files, data={"opts": DEEP}, headers=jonas)
    assert r.status_code == 422, r.text
    assert r.json()["detail"]["code"] == "invalid_input"
