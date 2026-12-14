"""Tijdelijke bestanden opruimen (app/tmpclean.py): standalone bij het starten alles, in het
cluster en elk uur alleen wat ouder is dan KEEP_S."""

from __future__ import annotations

import os
import time

import pytest

from app import tmpclean
from app.config import Settings

pytestmark = pytest.mark.anyio


def _settings(tmp_path, mode="standalone") -> Settings:
    return Settings(data_dir=tmp_path, mode=mode)


def _old(path, age):
    t = time.time() - age
    os.utime(path, (t, t))


def _maak(tmp_path):
    blobs_tmp = tmp_path / "blobs" / ".tmp"
    office_tmp = tmp_path / "office" / ".tmp"
    for d in (blobs_tmp, office_tmp):
        d.mkdir(parents=True)
    oud = blobs_tmp / "oud"
    oud.mkdir()
    (oud / "in-0").write_bytes(b"x")
    _old(oud / "in-0", tmpclean.KEEP_S + 60)
    _old(oud, tmpclean.KEEP_S + 60)
    # Een oude map waarin net nog geschreven is: jong
    bezig = blobs_tmp / "bezig"
    bezig.mkdir()
    (bezig / "uit.pdf").write_bytes(b"x")
    _old(bezig, tmpclean.KEEP_S + 60)
    (office_tmp / "vers.pdf").write_bytes(b"x")
    los = office_tmp / "los"
    los.write_bytes(b"x")
    _old(los, tmpclean.KEEP_S + 60)
    split = blobs_tmp / "split-abc.part"
    split.write_bytes(b"x")
    _old(split, tmpclean.KEEP_S + 60)
    return blobs_tmp, office_tmp


async def test_elk_uur_alleen_wat_oud_is(tmp_path):
    blobs_tmp, office_tmp = _maak(tmp_path)
    assert await tmpclean.sweep(_settings(tmp_path)) == 2
    assert sorted(p.name for p in blobs_tmp.iterdir()) == ["bezig", "split-abc.part"]
    assert [p.name for p in office_tmp.iterdir()] == ["vers.pdf"]


async def test_bij_het_starten(tmp_path):
    blobs_tmp, office_tmp = _maak(tmp_path)
    # Cluster: de datamap is gedeeld, dus ook bij het starten alleen wat oud is
    assert await tmpclean.sweep(_settings(tmp_path, "cluster"), at_start=True) == 2
    # Standalone: alles (behalve de kopieën van blobsplit)
    assert await tmpclean.sweep(_settings(tmp_path), at_start=True) == 2
    assert [p.name for p in blobs_tmp.iterdir()] == ["split-abc.part"]
    assert list(office_tmp.iterdir()) == []


async def test_zonder_mappen(tmp_path):
    assert await tmpclean.sweep(_settings(tmp_path)) == 0
