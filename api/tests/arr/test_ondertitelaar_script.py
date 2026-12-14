"""De pure stukjes van infra/ondertitelaar/ondertitelaar.py (de container draait niet in CI)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "infra" / "ondertitelaar" / "ondertitelaar.py"
spec = importlib.util.spec_from_file_location("ondertitelaar", SCRIPT)
assert spec is not None and spec.loader is not None
ot = importlib.util.module_from_spec(spec)
sys.modules["ondertitelaar"] = ot
spec.loader.exec_module(ot)


def test_chunks_and_time() -> None:
    assert ot.chunks(0) == 1
    assert ot.chunks(300) == 1
    assert ot.chunks(300.5) == 2
    assert ot.chunks(7200) == 24
    assert ot.time_enough(140, None)  # eerste stuk: 90 s × 1,5
    assert not ot.time_enough(130, None)
    assert ot.time_enough(30, 20.0)
    assert ot.vram_free_mb("8192, 5000\n") == 3192
    assert ot.vram_free_mb("rommel") is None


def test_merge_shifts_and_cleans() -> None:
    first = "1\n00:00:01,000 --> 00:00:02,000\nHallo\n\n2\n00:04:59,000 --> 00:05:00,000\n♪\n"
    second = (
        "1\n00:00:00,500 --> 00:00:01,500\nTot straks\n\n"
        "2\n00:00:02,000 --> 00:00:03,000\nTot straks\n\n"
        "3\n00:00:04,000 --> 00:00:05,000\n[Music]\n"
    )
    out = ot.merge([first, second])
    assert out == (
        "1\n00:00:01,000 --> 00:00:02,000\nHallo\n\n"
        "2\n00:05:00,500 --> 00:05:03,000\nTot straks\n\n"
    )
    assert ot.merge(["", "geen srt"]) == ""


def test_language_of() -> None:
    assert ot.language_of('{"result": {"language": "nl"}}') == "nl"
    assert ot.language_of('{"result": {}}') is None
    assert ot.language_of("kapot") is None
    assert ot.language_of('{"result": {"language": "<script>"}}') is None


def test_een_stuk_met_whisper_cli(tmp_path, monkeypatch) -> None:
    """Online-test 13/12: whisper-cli schrijft <-of>.srt en <-of>.json (chunk_0000.part.json);
    het script zocht chunk_0000.json en elke film mislukte met "No such file or directory"."""
    calls = []

    def run(cmd):
        calls.append(cmd)
        if cmd[0] == "whisper-cli":
            prefix = cmd[cmd.index("-of") + 1]
            Path(f"{prefix}.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nHallo\n")
            Path(f"{prefix}.json").write_text('{"result": {"language": "nl"}}')
        else:
            Path(cmd[-1]).write_bytes(b"wav")

    monkeypatch.setattr(ot, "run", run)
    found = ot.do_chunk(
        tmp_path / "audio.wav", tmp_path, 0, tmp_path / "m.bin", "auto", "transcribe"
    )
    assert found == "nl"
    assert (tmp_path / "chunk_0000.srt").read_text().endswith("Hallo\n")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["chunk_0000.srt"]
