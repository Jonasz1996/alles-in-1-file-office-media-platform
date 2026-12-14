"""De werkmap en de fouten van de GPU-helpers (infra/ondertitelaar, infra/upscaler), bugfixronde 1
van 8/12: `Permission denied: '/work/<job>'` hield een Whisper-job elke minuut "bezig", en zo
kreeg de upscaler de kaart nooit. Beide scripts hebben dezelfde stukjes; de containers zelf
draaien niet in CI."""

from __future__ import annotations

import importlib.util
import io
import sys
import urllib.error
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parents[3] / "infra"


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(f"{name}_werkmap", INFRA / rel)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"{name}_werkmap"] = mod  # dataclasses zoeken hun module op
    spec.loader.exec_module(mod)
    return mod


HELPERS = {
    "ondertitelaar": (_load("ondertitelaar", "ondertitelaar/ondertitelaar.py"), "whisper"),
    "upscaler": (_load("upscaler", "upscaler/upscaler.py"), "upscaler"),
}


@pytest.fixture(params=sorted(HELPERS))
def helper(request):
    return HELPERS[request.param]


def test_werkmap_niet_schrijfbaar_dan_een_map_in_tmp(helper, tmp_path, monkeypatch):
    mod, _ = helper
    wanted = tmp_path / "work"
    assert mod.usable(wanted, "x-work") == wanted and wanted.is_dir()
    assert not list(wanted.iterdir())  # de proef ruimt op
    # Van root (of een mount die liegt): het proefbestand lukt niet
    real = Path.write_bytes

    def write(self, data):
        if self.parent == wanted:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", write)
    monkeypatch.setattr(mod.tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    lines: list[str] = []
    monkeypatch.setattr(mod, "log", lines.append)
    assert mod.usable(wanted, "x-work") == tmp_path / "tmp" / "x-work"
    assert "niet schrijfbaar" in lines[0] and str(wanted) in lines[0]


def test_als_root_gestart_de_mappen_klaarzetten_en_dan_als_de_dienstgebruiker(
    helper, tmp_path, monkeypatch
):
    mod, _ = helper
    work = tmp_path / "work"
    (work / "oud").mkdir(parents=True)
    (work / "oud" / "audio.wav").write_bytes(b"x")
    calls: list[tuple] = []
    monkeypatch.setattr(mod.os, "getuid", lambda: 0)
    monkeypatch.setattr(mod.os, "lchown", lambda p, u, g: calls.append(("chown", Path(p), u, g)))
    for name in ("setgroups", "setgid", "setuid"):
        monkeypatch.setattr(mod.os, name, lambda v, name=name: calls.append((name, v)))
    mod.prepare([work, tmp_path / "models"], uid=4242)
    chowned = {c[1] for c in calls if c[0] == "chown"}
    assert {work, work / "oud", work / "oud" / "audio.wav", tmp_path / "models"} <= chowned
    assert all(c[2:] == (4242, 4242) for c in calls if c[0] == "chown")
    # Pas na de mappen: groepen weg, dan gid en uid (in die volgorde, anders mag setgid niet meer)
    assert [c for c in calls if c[0] != "chown"] == [
        ("setgroups", []),
        ("setgid", 4242),
        ("setuid", 4242),
    ]

    # Niet als root gestart: niets aanraken
    calls.clear()
    monkeypatch.setattr(mod.os, "getuid", lambda: 10002)
    mod.prepare([work], uid=4242)
    assert calls == []


def test_een_job_die_blijft_falen_wordt_na_drie_keer_opgegeven(helper, tmp_path, monkeypatch):
    mod, prefix = helper
    monkeypatch.setattr(mod, "WORK", tmp_path)
    sent: list[tuple] = []
    monkeypatch.setattr(
        mod, "call", lambda method, path, body=None: sent.append((path, body)) or (204, None)
    )
    claim = {"id": "job-1", "name": "Film.mkv"}
    (tmp_path / "job-1").mkdir()

    def kapot(claim):
        raise PermissionError(13, "Permission denied", "/work/job-1")

    monkeypatch.setattr(mod, "work", kapot)
    errors: dict[str, int] = {}
    assert "(1 van 3)" in mod.attempt(claim, errors)
    assert "(2 van 3)" in mod.attempt(claim, errors)
    assert sent == []
    state = mod.attempt(claim, errors)
    assert state.startswith("Film.mkv mislukt: PermissionError")
    assert sent == [(f"/api/v1/{prefix}/jobs/job-1/fail", {"reason": sent[0][1]["reason"]})]
    assert "Permission denied" in sent[0][1]["reason"] and len(sent[0][1]["reason"]) <= 200
    assert not (tmp_path / "job-1").exists() and errors == {}

    # Het netwerk (de app herstart) telt niet; een geslaagde ronde zet de teller terug
    def weg(claim):
        raise urllib.error.URLError("Connection refused")

    monkeypatch.setattr(mod, "work", weg)
    sent.clear()
    for _ in range(5):
        assert "niet bereikbaar" in mod.attempt(claim, errors)
    assert sent == [] and errors == {}
    monkeypatch.setattr(mod, "work", kapot)
    mod.attempt(claim, errors)
    monkeypatch.setattr(mod, "work", lambda claim: None)
    assert mod.attempt(claim, errors) == "aan het werk" and errors == {}


class _Answer(io.BytesIO):
    def __init__(self, status: int, headers: dict[str, str]):
        super().__init__(b"")
        self.status, self.headers = status, headers

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_de_reden_van_niets_te_doen_komt_mee(helper, monkeypatch):
    mod, prefix = helper
    monkeypatch.setattr(mod, "URL", "http://platform.test")
    monkeypatch.setattr(
        mod.urllib.request,
        "urlopen",
        lambda req, timeout: _Answer(204, {"X-Platform-Note": "de kaart is van de upscaler"}),
    )
    assert mod.call("POST", f"/api/v1/{prefix}/claim") == (
        204,
        {"note": "de kaart is van de upscaler"},
    )
    monkeypatch.setattr(mod.urllib.request, "urlopen", lambda req, timeout: _Answer(204, {}))
    assert mod.call("POST", f"/api/v1/{prefix}/claim") == (204, None)


def test_de_images_starten_als_root_en_zetten_de_uid():
    """Geen USER meer in de Dockerfile (prepare() doet het); de uid staat in een ENV."""
    for rel, var in (
        ("ondertitelaar/Dockerfile", "WHISPER_UID"),
        ("upscaler/Dockerfile", "UPSCALER_UID"),
    ):
        text = (INFRA / rel).read_text()
        assert not [ln for ln in text.splitlines() if ln.startswith("USER ")], rel
        assert var in text, rel
