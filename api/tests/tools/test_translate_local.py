"""De eigen vertaalmotor (plugin vertalen-lokaal): routes via het Engels, taalherkenning, het
aparte proces (met een nep-ctranslate2 en nep-sentencepiece) en het plaatsen van een model."""

from __future__ import annotations

import io
import zipfile

import pytest

from app import plugins
from app.translate import engine, local, local_fetch, local_worker

pytestmark = pytest.mark.anyio

# Nep-rekenkern: zet de tekst tussen [map-van-het-model] en ], per zin
FAKE_CT2 = """
import os
class _R:
    def __init__(self, toks): self.hypotheses = [toks]
class Translator:
    def __init__(self, path, **kw): self.tag = os.path.basename(os.path.dirname(path))
    def translate_batch(self, batch, **kw):
        return [_R(["[" + self.tag + "]"] + list(t)) for t in batch]
"""
FAKE_SP = """
class SentencePieceProcessor:
    def __init__(self, model_file): pass
    def encode(self, s, out_type=str): return s.split(" ")
    def decode(self, toks): return toks[0] + " ".join(toks[1:])
"""


def _runtime(settings) -> None:
    rt = local.runtime_dir(settings)
    rt.mkdir(parents=True)
    (rt / "ctranslate2.py").write_text(FAKE_CT2)
    (rt / "sentencepiece.py").write_text(FAKE_SP)
    (rt / ".klaar").write_text("ok")


def _model(settings, src: str, dst: str) -> None:
    path = local.models_dir(settings) / f"{src}_{dst}"
    (path / "model").mkdir(parents=True)
    (path / "model" / "model.bin").write_bytes(b"x")
    (path / "sentencepiece.model").write_bytes(b"x")


def test_talen_en_routes():
    assert local.wanted_languages("NL, fr;de en nl xx1") == ["nl", "fr", "de"]
    pairs = set(local.wanted_pairs(["nl", "fr"]))
    assert local.route(pairs, "nl", "fr") == [("nl", "en"), ("en", "fr")]
    assert local.route(pairs, "nl", "en") == [("nl", "en")]
    assert local.route(pairs, "nl", "de") is None
    assert local.detect(["Dit is een zin van mij en het is niet lang"], {"nl", "en"}) == "nl"
    assert local.detect(["This is the thing and it is not"], {"nl", "en"}) == "en"


def test_zinnen_splitsen():
    text = "  Eén zin. Nog één!  En de derde\n"
    parts = local_worker.split(text)
    assert "".join(parts) == text
    assert [p.strip() for p in parts[::2]] == ["Eén zin.", "Nog één!", "En de derde"]


async def test_motor_via_engels(settings):
    with pytest.raises(engine.EngineError):
        local.Local(settings)
    _runtime(settings)
    for pair in local.wanted_pairs(["nl", "fr"]):
        _model(settings, *pair)
    motor = local.Local(settings)
    langs = {lang["code"]: lang["targets"] for lang in await motor.languages()}
    assert langs["nl"] == ["en", "fr"]
    out, detected = await motor.translate(["Dit is een zin. Nog een.", ""], "auto", "fr")
    assert detected == "nl"
    assert out == ["[en_fr][nl_en]Dit is een zin. [en_fr][nl_en]Nog een.", ""]


async def test_route_gebruikt_eigen_motor(client, admin, settings, monkeypatch):
    jonas, _ = admin
    real_on = plugins.on
    monkeypatch.setattr(plugins, "on", lambda pid: pid == "vertalen-lokaal" or real_on(pid))
    r = await client.get("/api/v1/tools/translate/config", headers=jonas)
    body = r.json()
    assert body["configured"] is False and body["local"]["ready"] is False
    _runtime(settings)
    for pair in local.wanted_pairs(["nl"]):
        _model(settings, *pair)
    r = await client.get("/api/v1/tools/translate/config", headers=jonas)
    body = r.json()
    assert body["configured"] is True and body["local"]["pairs"] == ["en-nl", "nl-en"]
    r = await client.post(
        "/api/v1/tools/translate",
        json={"text": "Hallo.\n\nTot ziens.", "source": "nl", "target": "en"},
        headers=jonas,
    )
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "[nl_en]Hallo.\n\n[nl_en]Tot ziens."


def test_model_plaatsen(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("translate-nl_en-1_8/model/model.bin", b"m")
        z.writestr("translate-nl_en-1_8/sentencepiece.model", b"s")
        z.writestr("translate-nl_en-1_8/stanza/groot.pt", b"weg")
    src = tmp_path / "m.zip"
    src.write_bytes(buf.getvalue())
    work, dest = tmp_path / "werk", tmp_path / "nl_en"
    local_fetch._safe_extract(src, work, local_fetch._keep_model)
    local_fetch._place_model(work, dest)
    assert local.model_ok(dest) and not (dest / "stanza").exists()

    bad = tmp_path / "slecht.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("../buiten.txt", b"x")
    with pytest.raises(local_fetch.FetchError):
        local_fetch._safe_extract(bad, tmp_path / "w2")


async def test_wheel_met_verkeerde_sha(settings, monkeypatch):
    async def fetch(url):
        yield b"niet de wheel"

    monkeypatch.setattr(local_fetch.install, "fetch", fetch)
    with pytest.raises(local_fetch.FetchError, match="sha256"):
        await local_fetch._download(settings, "https://x/y.whl", "0" * 64)
    assert not local.runtime_ok(settings)
