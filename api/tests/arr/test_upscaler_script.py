"""De pure stukjes van infra/upscaler/upscaler.py (de container zelf draait niet in CI)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[3] / "infra" / "upscaler" / "upscaler.py"
spec = importlib.util.spec_from_file_location("upscaler", SCRIPT)
assert spec is not None and spec.loader is not None
up = importlib.util.module_from_spec(spec)
sys.modules["upscaler"] = up  # dataclasses zoeken hun module op
spec.loader.exec_module(up)


def test_segments_and_tiles() -> None:
    assert up.segments(0) == 1
    assert up.segments(10) == 1
    assert up.segments(10.01) == 2
    assert up.segments(7200) == 720
    assert up.tile_for(8192) == 400
    assert up.tile_for(4096) == 256
    assert up.tile_for(3000) == 128
    assert up.tile_for(1024) == 64


def test_time_and_vram() -> None:
    assert up.time_enough(120, None)  # eerste stuk: 60 s × 1,3
    assert not up.time_enough(70, None)
    assert up.time_enough(40, 30)
    assert not up.time_enough(38, 30)
    assert up.vram_free_mb("8192, 3000\n") == 5192
    assert up.vram_free_mb("rommel") is None


def test_modellen_per_soort_en_stijl() -> None:
    """Foto's en film met het fotomodel (×4, daarna lanczos naar de vraag), tekeningen met het
    anime-model, en een video met animatie met het snelle videomodel ×2."""
    assert up.plan("image", "natuurlijk", 2) == up.Plan("realesrgan-x4plus", 4, 2)
    assert up.plan("image", "natuurlijk", 4) == up.Plan("realesrgan-x4plus", 4, 4)
    assert up.plan("image", "animatie", 4) == up.Plan("realesrgan-x4plus-anime", 4, 4)
    assert up.plan("video", "animatie", 2) == up.Plan("realesr-animevideov3", 2, 2)
    assert up.plan("video", "natuurlijk", 2) == up.Plan("realesrgan-x4plus", 4, 2)
    # Met het fotomodel zijn de tijdelijke beelden 4× zo groot: kortere stukken
    assert up.segment_s("natuurlijk") == 2 and up.segment_s("animatie") == 10
    assert up.segments(7200, up.segment_s("natuurlijk")) == 3600


def test_foto_onder_de_grens() -> None:
    assert up.image_scale(4000, 3000, 4) == 4  # 192 MP
    assert up.image_scale(6000, 4000, 4) == 2  # ×4 is 384 MP: dan ×2
    assert up.image_scale(6000, 4000, 2) == 2
    assert up.image_scale(12000, 9000, 4) is None  # ook ×2 is te groot


def test_gpu_fout_herkennen(monkeypatch, tmp_path) -> None:
    """Testronde 13/12: zonder Vulkan-GPU niet claimen; de fout herkennen en bewaren."""
    assert up.gpu_problem("[0] Invalid GPU device")
    assert up.gpu_problem("vkCreateInstance failed -9")
    assert not up.gpu_problem("CUDA out of memory")

    calls: list[list[str]] = []

    class Done:
        def __init__(self, cmd):
            self.returncode = 0 if cmd[0] == "ffmpeg" else 255
            self.stdout = ""
            self.stderr = "" if cmd[0] == "ffmpeg" else "[0] invalid gpu device\n"

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        return Done(cmd)

    monkeypatch.setattr(up.subprocess, "run", fake_run)
    up._gpu.update(at=0.0, error=None)
    assert up.gpu_error() == "[0] invalid gpu device"
    n = len(calls)
    assert up.gpu_error() == "[0] invalid gpu device"  # bewaard: niet opnieuw proberen
    assert len(calls) == n
    try:
        up.run(["realesrgan-ncnn-vulkan", "-i", "x"])
    except up.NoGpu as exc:
        assert "invalid gpu device" in str(exc)
    else:
        raise AssertionError("NoGpu verwacht")
