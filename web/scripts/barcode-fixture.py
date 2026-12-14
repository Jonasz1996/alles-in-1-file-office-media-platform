"""Maakt web/src/tools/lib/barcode.fixture.json opnieuw (backlog-tools 78).

    uv run --with python-barcode==0.16.1 python web/scripts/barcode-fixture.py \\
        web/src/tools/lib/barcode.fixture.json
"""

import json
import random
import sys

from barcode import EAN13, Code128

texts = [
    "x",
    "1234567890",
    "Hallo wereld",
    "ABC-123",
    "0000",
    "12",
    "123",
    "1234",
    "12345",
    "123456",
    "A1234",
    "A12345",
    "1234A",
    "12345A",
    "AB1234CD",
    "AB123456CD",
    "a1b2c3d4",
    "~!@#$%^&*()_+",
    '{}|:"<>?',
    r"`-=[]\;',./",
    "Bestelnummer 2026-11-30",
    "https://example.org/s/abc",
    "SKU 000123456789",
    "9",
    "99",
    "999999999999",
    "1234567",
    "12345678901",
    "ZZ",
    "lowercase only",
    "MiXeD CaSe 42",
    "   spaties   ",
    "0",
    "00",
    "000",
    "07a",
    "a07",
    "a0707",
    "a07070",
    "2026",
    "x2026y",
    "1 2 3 4",
    "!!!",
    "Platform",
    "Doos 17 van 20",
    "1111111111111111",
    "12a34b56c78d",
    "EAN?",
    "QWERTYUIOPASDFGHJKLZXCVBNM",
    "the quick brown fox 1234",
]
assert len(texts) == 50
out = {"code128": [], "ean13": []}
for t in texts:
    c = Code128(t)
    out["code128"].append([t, c.build()[0]])
rng = random.Random(13)  # vaste reeks
for _ in range(10):
    d = "".join(rng.choice("0123456789") for _ in range(12))
    e = EAN13(d)
    out["ean13"].append([d, e.get_fullcode(), e.build()[0]])
with open(sys.argv[1], "w") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
