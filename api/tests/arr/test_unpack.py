"""Archieven in een download uitpakken vóór de import (bug 7 van 6/12)."""

from __future__ import annotations

import zipfile
from pathlib import Path

from app import libarchive
from app.arr import unpack
from app.media import classify


def test_more_video_types():
    for ext in ("mkv", "avi", "divx", "vob", "m2ts", "flv", "wmv", "asf", "rmvb", "3gp", "ogm"):
        assert ext in classify.VIDEO
    assert "iso" not in classify.VIDEO


def test_volumes_grouped_in_order(tmp_path: Path):
    names = [
        "Film.part02.rar", "Film.part01.rar", "Film.part10.rar",
        "Oud.rar", "Oud.r01", "Oud.r00", "Los.zip", "film.nfo",
    ]  # fmt: skip
    files = []
    for n in names:
        (tmp_path / n).write_bytes(b"x")
        files.append(tmp_path / n)
    groups = {g[0].name: [p.name for p in g] for g in unpack.archives(files)}
    assert groups["Film.part01.rar"] == ["Film.part01.rar", "Film.part02.rar", "Film.part10.rar"]
    assert groups["Oud.rar"] == ["Oud.rar", "Oud.r00", "Oud.r01"]
    assert groups["Los.zip"] == ["Los.zip"]
    assert len(groups) == 3


def test_unpack_zip_and_7z_once(tmp_path: Path):
    dl = tmp_path / "Film.2024.1080p"
    dl.mkdir()
    with zipfile.ZipFile(dl / "film.zip", "w") as zf:
        zf.writestr("Film.2024.1080p.mkv", b"video" * 100)
        zf.writestr("../../ontsnapt.mkv", b"nee")
        zf.writestr("readme.exe", b"nee")
        zf.writestr("Film.2024.1080p.nl.srt", b"1\n")
    src = tmp_path / "in7z.avi"
    src.write_bytes(b"avi" * 100)
    libarchive.write_7z(dl / "extra.7z", [libarchive.WriteItem("Map/Extra.avi", False, src, 0.0)])
    assert unpack.unpack(dl) == 4
    out = dl / unpack.OUT
    found = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
    assert "film/Film.2024.1080p.mkv" in found and "film/Film.2024.1080p.nl.srt" in found
    assert "film/ontsnapt.mkv" in found  # naam opgeschoond, binnen _uitgepakt
    assert "extra/Extra.avi" in found
    assert not any(f.endswith("readme.exe") for f in found)
    assert not (tmp_path / "ontsnapt.mkv").exists()
    assert unpack.unpack(dl) == 0  # tweede keer: niets


def test_broken_archive_is_skipped(tmp_path: Path):
    (tmp_path / "kapot.rar").write_bytes(b"Rar!\x1a\x07\x00 kapot")
    (tmp_path / "film.mkv").write_bytes(b"x")
    assert unpack.unpack(tmp_path) == 0
