"""Afspeeldiagnose: de logregel bij play en de bron voor de i-knop."""

from app.media import playlog
from app.media.types import ClientProfile, Plan, Probe, Stream


def _probe() -> Probe:
    return Probe(
        container="matroska",
        streams=[
            Stream(index=0, type="video", codec="hevc", codec_string="hvc1.1.6.L120.90"),
            Stream(index=1, type="audio", codec="eac3", codec_string="ec-3", channels=6),
        ],
    )


def _profile() -> ClientProfile:
    return ClientProfile.model_validate(
        {
            "client": {"kind": "web", "name": "Chrome 142", "app": "web"},
            "engines": {"mse": True, "native_hls": True},
            "file": ["video/mp4"],
            "codecs": {"hvc1.1.6.L120.90": {"mse": True, "file": True}, "ec-3": {"file": True}},
        }
    )


def test_line_met_plan() -> None:
    probe = _probe()
    audio = probe.audio_streams()[0]
    text = playlog.line(
        "n1", _profile(), probe, audio, plan=Plan(mode="remux", reasons=["container"])
    )
    assert "client='Chrome 142'" in text
    assert "engines=mse,hls" in text
    assert "bron=matroska" in text
    assert "video=hvc1.1.6.L120.90[mse,file]" in text
    assert "audio=ec-3[file]/6ch" in text
    assert text.endswith("-> remux (container)")


def test_line_geweigerd_en_source() -> None:
    probe = _probe()
    audio = probe.audio_streams()[0]
    text = playlog.line("n1", _profile(), probe, audio, error="media_unsupported")
    assert text.endswith("-> geweigerd (media_unsupported)")
    src = playlog.source_info(probe, audio)
    assert (src.container, src.video, src.audio, src.audio_channels) == (
        "matroska",
        "hvc1.1.6.L120.90",
        "ec-3",
        6,
    )


def test_report_line_started_met_eerste_beeld() -> None:
    """Backlog 21: bij started de tijd tot het eerste beeld in de regel."""
    from app.media.playlog import PlayReport, report_line

    r = PlayReport(event="started", engine="mse", mode="remux", ttff_ms=1234)
    line = report_line("n1", "Chrome", r)
    assert line.startswith("afspeelmelding node=n1 client='Chrome' started engine=mse mode=remux")
    assert line.endswith("eerste_beeld=1234ms")
