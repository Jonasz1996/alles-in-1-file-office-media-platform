"""Willekeurige maar geldige combinaties van omzet-opties geven altijd een beeld, nooit een
crash (backlog-tools punt 128). Vaste seed: een fout is te herhalen."""

from __future__ import annotations

import random

from PIL import Image

from app.convert import work

CASES = 1000


def _opts(rnd: random.Random) -> dict:
    pick = {
        "format": rnd.choice([f for f in work.FORMATS if f != "pdf"]),
        "quality": rnd.randint(1, 100),
        "rotate": rnd.choice([0, 90, 180, 270]),
        "flip": rnd.choice(["", "h", "v"]),
        "straighten": rnd.randint(-45, 45),
        "aspect": rnd.choice(["", *work.ASPECTS]),
        "max_side": rnd.choice([0, 16, 30, 500]),
        "gray": rnd.random() < 0.3,
        "sepia": rnd.random() < 0.2,
        "invert": rnd.random() < 0.2,
        "auto": rnd.random() < 0.3,
        "blur": rnd.choice([0, 0, 1, 10]),
        "pixelate": rnd.choice([0, 0, 2, 20]),
        "brightness": rnd.randint(0, 300),
        "contrast": rnd.randint(0, 300),
        "sharpness": rnd.randint(0, 300),
        "round": rnd.random() < 0.2,
        "transparent": {
            "color": rnd.choice(["#ffffff", "#ff0000"]),
            "tolerance": rnd.randint(0, 100),
        },
        "mark": {
            "text": rnd.choice(["©", "VOORBEELD", "Ünïcødé ✓"]),
            "position": rnd.choice([*work.MARK_POSITIONS, "tile"]),
            "size": rnd.randint(1, 30),
            "opacity": rnd.randint(5, 100),
        },
        "border": {"size": rnd.choice([1, 25]), "color": "#000000"},
        "strip": rnd.choice(["", "gps", "all"]),
    }
    # Telkens een willekeurig deel, zodat ook weinig opties tegelijk getest worden
    keys = rnd.sample(sorted(pick), rnd.randint(1, len(pick)))
    return {k: pick[k] for k in keys}


def test_omzetten_fuzz(tmp_path):
    rnd = random.Random(128)
    sources = []
    for n, (mode, size) in enumerate(
        (("RGBA", (40, 30)), ("RGB", (17, 61)), ("L", (5, 5)), ("P", (64, 64)))
    ):
        path = tmp_path / f"bron{n}.png"
        Image.new(mode, size, 120).save(path)
        sources.append(path)
    for case in range(CASES):
        opts = _opts(rnd)
        out = tmp_path / f"uit{case}"
        out.mkdir()
        src = sources[case % len(sources)]
        try:
            path, _ = work.convert(src, out, opts)
        except Exception as e:  # noqa: BLE001 - de melding moet de invoer tonen
            raise AssertionError(f"geval {case} ({src.name}): {opts!r} gaf {e!r}") from e
        with Image.open(path) as img:
            assert img.width >= 1 and img.height >= 1
