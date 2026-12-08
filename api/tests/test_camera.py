"""Camera's (plugin camera; app/camera.py, routers/camera.py, infra/camera/opnemer.py,
docs/camera.md). De opnemer draait hier in hetzelfde proces (zonder ffmpeg): zijn HTTP-API, de
opslag op schijf en het opruimen; de app praat er echt mee over HTTP."""

from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app import camera
from app.main import app
from app.models import Job, Notification
from app.plugins import catalog, runtime
from tests.factories import maker
from tests.test_shares import person

SCRIPT = Path(__file__).resolve().parents[2] / "infra" / "camera" / "opnemer.py"
spec = importlib.util.spec_from_file_location("opnemer", SCRIPT)
assert spec is not None and spec.loader is not None
op = importlib.util.module_from_spec(spec)
sys.modules["opnemer"] = op
spec.loader.exec_module(op)

pytestmark = pytest.mark.anyio
API = "/api/v1/camera"
ADMIN_API = "/api/v1/admin/camera"
PLUGINS = "/api/v1/admin/plugins"
TOKEN = "een-token-van-minstens-16"


# --- de opnemer: pure stukjes ------------------------------------------------------------------


def test_manifest():
    p = catalog.by_id()["camera"]
    assert p.builtin and not p.default_on and p.off_by_default
    assert p.tasks == ("app.camera:watch",) and not p.migrations
    assert {o.key for o in p.options} == {"recorder_url", "token"}


def test_camera_instellingen():
    cam = op.clean_camera({"id": "Voordeur", "url": "rtsp://10.0.0.5/stream1"})
    assert cam["id"] == "voordeur" and cam["mode"] == "beweging" and cam["retention_days"] == 7
    assert cam["motion"]["enabled"] and cam["motion"]["percent"] == 1.0
    assert op.clean_camera({"id": "a", "onvif": {"host": "10.0.0.6"}})["onvif"]["port"] == 80
    for bad in (
        {"id": "a b", "url": "rtsp://x/"},
        {"id": "a"},
        {"id": "a", "url": "file:/etc/passwd"},
        {"id": "a", "url": "ftp://x/"},
        {"id": "a", "url": "rtsp://x/", "mode": "soms"},
        {"id": "a", "onvif": {"host": "x;rm"}},
    ):
        with pytest.raises(ValueError):
            op.clean_camera(bad)
    # Een leeg wachtwoord houdt het oude
    old = op.clean_config({"cameras": [{"id": "a", "url": "rtsp://x/", "password": "geheim"}]})
    new = op.clean_config({"cameras": [{"id": "a", "url": "rtsp://y/"}]}, old)
    assert new["cameras"][0]["password"] == "geheim"
    with pytest.raises(ValueError):
        op.clean_config({"cameras": [{"id": "a", "url": "rtsp://x/"}] * 2})
    pub = op.public_config(
        op.clean_config({"cameras": [{"id": "a", "url": "rtsp://u:pw@x:554/s", "password": "p"}]})
    )
    assert pub["cameras"][0]["url"] == "rtsp://u:***@x:554/s"
    assert pub["cameras"][0]["has_password"] and "password" not in pub["cameras"][0]


def test_login_in_adres_en_verbergen():
    assert op.with_login("rtsp://10.0.0.5:554/s", "admin", "p@ss:1") == (
        "rtsp://admin:p%40ss%3A1@10.0.0.5:554/s"
    )
    assert op.with_login("rtsp://a:b@x/s", "admin", "p") == "rtsp://a:b@x/s"
    assert op.with_login("rtsp://x/s", "", "") == "rtsp://x/s"
    cam = {"password": "zeer-geheim"}
    line = "rtsp://admin:zeer-geheim@10.0.0.5/s: 401 Unauthorized"
    assert "zeer-geheim" not in op.hide_secrets(line, cam)
    assert op.hide_secrets("rtsp://a:b@h/x", {}) == "rtsp://a:***@h/x"


def test_ffmpeg_opdrachten():
    rec = op.record_cmd("rtsp://x/s", "voordeur", 60)
    assert ["-c:v", "copy"] == rec[rec.index("-c:v") : rec.index("-c:v") + 2]
    assert "-rtsp_transport" in rec and rec[-1].endswith("voordeur/%Y-%m-%d/%H%M%S.mp4")
    assert "movflags=+frag_keyframe+empty_moov+default_base_moof" in rec
    det = op.detect_cmd("http://x/mjpeg", Path("/d/live/a.jpg"), 2)
    assert "-rw_timeout" in det and "pipe:1" in det and det[-1] == "/d/live/a.jpg"
    assert "fps=2" in det[det.index("-filter_complex") + 1]


def test_beweging():
    size = op.DETECT_W * op.DETECT_H
    still = bytes([100]) * size
    box = bytearray(still)
    for i in range(size // 20):  # 5 % van het beeld
        box[i] = 230
    moved = bytes(box)
    assert op.changed_fraction(still, moved, 25) == pytest.approx(0.05, abs=0.001)
    assert op.changed_fraction(still, still, 25) == 0
    m = op.Motion(percent=1.0, pixel=25, min_frames=2, post_s=5)
    t = 1000.0
    seq = [still, moved, still, moved, still]
    out = [m.feed(f, t + i)[0] for i, f in enumerate(seq)]
    assert out == [None, None, "start", "update", "update"]
    # Licht aan (bijna alles anders): geen beweging
    m2 = op.Motion(1.0, 25, 1, 5)
    m2.feed(still, 0)
    assert m2.feed(bytes([255]) * size, 1)[0] is None
    # Einde post_s na de laatste beweging
    assert m.feed(still, t + 9)[0] is None
    assert m.feed(still, t + 9.5)[0] == "end"


def test_bereik_en_onvif():
    assert op._range("bytes=0-99", 1000) == (0, 99)
    assert op._range("bytes=900-", 1000) == (900, 999)
    assert op._range("bytes=-100", 1000) == (900, 999)
    assert op._range("bytes=2000-", 1000) is None
    assert op._range("onzin", 1000) is None
    xml = (
        b'<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
        b'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><e:Body><d:ProbeMatches>'
        b"<d:ProbeMatch><d:XAddrs>http://10.0.0.7:8000/onvif/device_service</d:XAddrs>"
        b"<d:Scopes>onvif://www.onvif.org/name/Tuin%20Cam onvif://www.onvif.org/hardware/C200"
        b"</d:Scopes></d:ProbeMatch></d:ProbeMatches></e:Body></e:Envelope>"
    )
    m = op.parse_probe_match(xml)
    assert m == {
        "host": "10.0.0.7", "port": 8000,
        "xaddrs": ["http://10.0.0.7:8000/onvif/device_service"],
        "name": "Tuin Cam", "hardware": "C200",
    }  # fmt: skip
    assert op.parse_probe_match(b"<x/>") is None
    header = op.ws_security("admin", "pw", datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC), b"n" * 16)
    assert "2026-01-02T03:04:05.000Z" in header and "PasswordDigest" in header


# --- de opnemer: ONVIF op een andere poort, fouten in gewone woorden (bugfixronde 8/12) ---------


class _Onvif(BaseHTTPRequestHandler):
    """Een nep-camera met ONVIF: datum, capabilities, info, profielen en stream-adressen."""

    port = 0
    user = "admin"

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        if "GetSystemDateAndTime" in body:
            now = datetime.now(UTC)
            inner = (
                f"<UTCDateTime><Date><Year>{now.year}</Year><Month>{now.month}</Month>"
                f"<Day>{now.day}</Day></Date><Time><Hour>{now.hour}</Hour>"
                f"<Minute>{now.minute}</Minute><Second>{now.second}</Second></Time></UTCDateTime>"
            )
        elif f"<Username>{self.user}</Username>" not in body:
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        elif "GetCapabilities" in body:
            inner = f"<Media><XAddr>http://127.0.0.1:{self.port}/onvif/media</XAddr></Media>"
        elif "GetDeviceInformation" in body:
            inner = "<Manufacturer>Reolink</Manufacturer><Model>RLC-510A</Model>"
        elif "GetProfiles" in body:
            inner = "".join(
                f'<Profiles token="{t}"><Name>{t}</Name><VideoEncoderConfiguration>'
                f"<Encoding>H264</Encoding><Resolution><Width>{w}</Width><Height>{h}</Height>"
                "</Resolution></VideoEncoderConfiguration></Profiles>"
                for t, w, h in (("main", 2560, 1440), ("sub", 640, 360))
            )
        elif "GetStreamUri" in body:
            which = "main" if ">main<" in body else "sub"
            inner = f"<Uri>rtsp://127.0.0.1:554/h264Preview_01_{which}</Uri>"
        else:
            inner = ""
        data = (
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>'
            f"<R>{inner}</R></s:Body></s:Envelope>"
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/soap+xml")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class _NoOnvif(BaseHTTPRequestHandler):
    """De webserver van een Reolink op poort 80: antwoordt, maar /onvif bestaat er niet."""

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()


def _serve(handler) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1]


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_onvif_op_een_andere_poort(monkeypatch):
    web, web_port = _serve(_NoOnvif)
    cam, cam_port = _serve(_Onvif)
    _Onvif.port = cam_port
    try:
        # Poort 80 van een Reolink: 404. De opnemer probeert de poorten van andere merken
        monkeypatch.setattr(op, "ONVIF_PORTS", (_closed_port(), cam_port))
        r = op.probe("127.0.0.1", web_port, "admin", "pw")
        assert r["port"] == cam_port and r["info"]["manufacturer"] == "Reolink"
        assert [p["stream_uri"] for p in r["profiles"]] == [
            "rtsp://127.0.0.1:554/h264Preview_01_main",
            "rtsp://127.0.0.1:554/h264Preview_01_sub",
        ]
        # Daar ONVIF, maar de login klopt niet: dat zeggen, met de poort
        with pytest.raises(op.OnvifError) as e:
            op.probe("127.0.0.1", web_port, "iemand", "pw")
        assert e.value.kind == "auth" and f"poort {cam_port}" in str(e.value)
        # Nergens ONVIF: een duidelijke fout met wat je kunt doen
        monkeypatch.setattr(op, "ONVIF_PORTS", (_closed_port(),))
        with pytest.raises(op.OnvifError) as e:
            op.probe("127.0.0.1", web_port, "admin", "pw")
        msg = str(e.value)
        assert e.value.kind == "missing" and "zonder ONVIF (fout 404)" in msg
        assert "Ook op poort" in msg and "Reolink" in msg
        # Niets op de poort
        monkeypatch.setattr(op, "ONVIF_PORTS", ())
        with pytest.raises(op.OnvifError) as e:
            op.probe("127.0.0.1", _closed_port(), "admin", "pw")
        assert e.value.kind == "refused" and "niets luistert" in str(e.value)
    finally:
        web.shutdown()
        cam.shutdown()


def test_ffmpeg_fout_in_gewone_woorden():
    line = "[rtsp @ 0x55d0c0ffee00] method DESCRIBE failed: 401 Unauthorized"
    assert op.clean_line(line) == "method DESCRIBE failed: 401 Unauthorized"
    assert op.explain(line) == "gebruiker of wachtwoord klopt niet"
    assert "pad" in op.explain("rtsp://x/s: Server returned 404 Not Found")
    assert "RTSP aan" in op.explain("rtsp://10.0.0.5:554/s: Connection refused")
    assert "onbereikbaar" in op.explain("rtsp://10.0.0.5:554/s: No route to host")
    # Een poort met 5 erin is geen serverfout
    assert op.explain("rtsp://10.0.0.5:554/s: iets anders") == ""
    assert (
        op.clean_camera({"id": "a", "url": "rtsp://x/", "brand": "Reolink"})["brand"] == "reolink"
    )
    assert op.clean_camera({"id": "a", "url": "rtsp://x/", "brand": "<x>"})["brand"] == ""


def test_opnemer_logt_de_fout_van_ffmpeg(data, monkeypatch, tmp_path, capsys):
    """Bugfixronde 8/12 punt 11: in het log stond alleen "detect gestopt (1)"."""
    fake = tmp_path / "ffmpeg"
    fake.write_text(
        "#!/bin/sh\n"
        "echo '[rtsp @ 0x55d0c0ffee00] method DESCRIBE failed: 401 Unauthorized' >&2\n"
        "echo 'rtsp://admin:zeer-geheim@10.0.0.5:554/s: Server returned 401 Unauthorized' >&2\n"
        "exit 1\n"
    )
    fake.chmod(0o755)
    monkeypatch.setattr(op, "FFMPEG", str(fake))
    monkeypatch.setattr(op, "DOWN_AFTER_S", 0.0)
    cam = op.clean_camera(
        {"id": "voordeur", "url": "rtsp://10.0.0.5:554/s", "username": "admin",
         "password": "zeer-geheim", "mode": "geen"}
    )  # fmt: skip
    worker = op.Worker(cam, op.Events(data / "events.db"))
    worker.start()
    try:
        end = time.monotonic() + 10
        while not worker.reason and time.monotonic() < end:
            time.sleep(0.05)
        st = worker.status()
    finally:
        worker.shutdown()
    out = capsys.readouterr().out
    assert (
        "voordeur: detect gestopt (1): rtsp://admin:***@10.0.0.5:554/s: Server returned 401" in out
    )
    assert "(gebruiker of wachtwoord klopt niet)" in out and "zeer-geheim" not in out
    assert st["reason"] == "gebruiker of wachtwoord klopt niet"
    assert st["down_since"] == pytest.approx(worker.started) and not st["watching"]


# --- de opnemer: opslag en opruimen ------------------------------------------------------------


def _segment(data: Path, cam: str, start: float, seconds: float = 60, size: int = 1000) -> Path:
    when = datetime.fromtimestamp(start, UTC)
    p = data / "rec" / cam / when.strftime("%Y-%m-%d") / when.strftime("%H%M%S.mp4")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"m" * size)
    import os

    os.utime(p, (start + seconds, start + seconds))
    return p


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(op, "DATA", tmp_path / "cam")
    (tmp_path / "cam").mkdir()
    return tmp_path / "cam"


def test_opruimen_beweging_en_bewaartijd(data):
    events = op.Events(data / "events.db")
    now = time.time()
    base = now - 3600 - now % 60
    a = _segment(data, "tuin", base)  # zonder beweging
    b = _segment(data, "tuin", base + 60)  # met beweging
    c = _segment(data, "tuin", base + 120)  # beweging 5 s ervoor: binnen de marge
    d = _segment(data, "tuin", now - 30)  # loopt nog
    old = _segment(data, "tuin", now - 10 * 86400)
    eid = events.start("tuin", base + 70, 0.1)
    events.update(eid, base + 90, 0.2, done=True)
    e2 = events.start("tuin", base + 110, 0.1)
    events.update(e2, base + 115, 0.1, done=True)
    ancient = events.start("tuin", now - 10 * 86400, 0.1)
    events.update(ancient, now - 10 * 86400 + 5, 0.1, done=True)
    (data / "events" / "tuin").mkdir(parents=True)
    (data / "events" / "tuin" / f"{ancient}.jpg").write_bytes(b"j")

    cam = op.clean_camera({"id": "tuin", "url": "rtsp://x/", "retention_days": 3})
    op.prune_camera(cam, events, now, full=True)
    assert not a.exists() and b.exists() and c.exists() and d.exists()
    assert not old.exists() and not old.parent.exists()
    assert (
        events.get(ancient) is None and not (data / "events" / "tuin" / f"{ancient}.jpg").exists()
    )
    segs = op.segments("tuin", base, now + 1)
    assert [s["name"] for s in segs][:2] == [
        b.relative_to(data / "rec" / "tuin").as_posix(),
        c.relative_to(data / "rec" / "tuin").as_posix(),
    ]
    assert segs[0]["end"] == pytest.approx(base + 120)
    # Continu: alleen de bewaartijd
    _segment(data, "oprit", base)
    cont = op.clean_camera({"id": "oprit", "url": "rtsp://x/", "mode": "continu"})
    op.prune_camera(cont, events, now, full=True)
    assert len(op.segments("oprit", base - 1, now)) == 1


def test_schijf_vol_oudste_eerst(data, monkeypatch):
    now = time.time()
    first = _segment(data, "a", now - 5 * 86400)
    second = _segment(data, "b", now - 4 * 86400)
    free = iter([0, 0, 10**12])

    class Usage:
        def __init__(self, f):
            self.free = f

    monkeypatch.setattr(op.shutil, "disk_usage", lambda p: Usage(next(free)))
    op.free_space(op.Events(data / "events.db"), ["a", "b"], need=100)
    assert not first.exists() and not second.exists()


def test_vastgezet_blijft_staan(data, monkeypatch, capsys):
    """Opnemer 1.2: een vastgezet stuk tijd blijft staan (bewaartijd, stand "beweging", schijf
    vol), met de bewegingen erin. Losgemaakt ruimt de volgende ronde het op."""
    events = op.Events(data / "events.db")
    now = time.time()
    base = now - 3600 - now % 60
    los = _segment(data, "tuin", base)  # geen beweging: weg
    vast = _segment(data, "tuin", base + 60)  # geen beweging, wel vastgezet
    old = now - 10 * 86400 - now % 60
    oud_vast = _segment(data, "tuin", old)
    oud_los = _segment(data, "tuin", old + 120)
    pin = events.pin("tuin", base + 70, base + 80, "pakje", now)
    events.pin("tuin", old + 10, old + 20, "", now)
    keep = events.start("tuin", old + 12, 0.1)
    events.update(keep, old + 15, 0.1, done=True)
    drop = events.start("tuin", old + 200, 0.1)
    events.update(drop, old + 205, 0.1, done=True)

    cam = op.clean_camera({"id": "tuin", "url": "rtsp://x/", "retention_days": 3})
    op.prune_camera(cam, events, now, full=True)
    assert not los.exists() and vast.exists()
    assert oud_vast.exists() and not oud_los.exists()
    assert events.get(keep) is not None and events.get(drop) is None
    assert [p["note"] for p in events.pins("tuin", base, now)] == ["pakje"]
    assert events.pins("oprit") == []

    # Schijf vol en alleen nog vastgezet: niets weg, wel een regel in het log
    class Usage:
        free = 0

    monkeypatch.setattr(op.shutil, "disk_usage", lambda p: Usage())
    op.free_space(events, ["tuin"], need=100)
    assert vast.exists() and oud_vast.exists()
    assert "alleen vastgezette opnames over" in capsys.readouterr().out

    # Losgemaakt: de volgende ronde ruimt het op
    assert events.unpin("tuin", pin["id"]) and not events.unpin("tuin", pin["id"])
    op.prune_camera(cam, events, now, full=True)
    assert not vast.exists() and oud_vast.exists()

    # Continu: de bewaartijd per stuk laat het vastgezette ook staan
    cont = op.clean_camera(
        {"id": "oprit", "url": "rtsp://x/", "mode": "continu", "retention_days": 1}
    )
    cutoff = now - 86400
    weg = _segment(data, "oprit", cutoff - 300)
    blijft = _segment(data, "oprit", cutoff - 180)
    events.pin("oprit", cutoff - 170, cutoff - 160, "", now)
    op.prune_camera(cont, events, now, full=True)
    assert not weg.exists() and blijft.exists()


def test_per_uur_en_verwijderen(data):
    events = op.Events(data / "events.db")
    now = time.time()
    hour = now // 3600 * 3600 - 2 * 3600
    a = _segment(data, "tuin", hour, size=100)
    b = _segment(data, "tuin", hour + 60, size=200)
    c = _segment(data, "tuin", hour + 3600, seconds=30, size=300)
    e1 = events.start("tuin", hour + 10, 0.1)
    events.update(e1, hour + 20, 0.1, done=True)
    e2 = events.start("tuin", hour + 3610, 0.1)
    events.update(e2, hour + 3620, 0.1, done=True)
    rows = op.hours("tuin", events)
    assert rows == [
        {"start": hour, "segments": 2, "seconds": 120, "bytes": 300, "events": 1},
        {"start": hour + 3600, "segments": 1, "seconds": 30, "bytes": 300, "events": 1},
    ]
    assert op.hours("andere", events) == []

    # Verwijderen: niet wat vastgezet is, niet het stuk dat ffmpeg nog schrijft
    bezig = _segment(data, "tuin", now - 5, seconds=4, size=50)
    events.pin("tuin", hour + 70, hour + 80, "", now)
    out = op.delete_range("tuin", hour, now + 60, events, now)
    assert out == {"deleted": 2, "bytes": 400, "pinned": 1, "open": 1, "events": 2}
    assert not a.exists() and b.exists() and not c.exists() and bezig.exists()
    assert events.get(e1) is None and events.get(e2) is None


def _rec(url: str, method: str, path: str, **kw):
    import httpx

    headers = {"Authorization": f"Bearer {TOKEN}"}
    return httpx.request(method, url + path, headers=headers, timeout=30, **kw)


def test_opnemer_vastzetten_en_verwijderen_over_http(recorder):
    rec, url = recorder
    rec.store.save({"cameras": [{"id": "tuin", "url": "rtsp://x/", "retention_days": 5}]})
    now = time.time()
    start = now - 600 - now % 60
    seg = _segment(op.DATA, "tuin", start, size=700)
    eid = rec.events.start("tuin", start + 5, 0.1)
    rec.events.update(eid, start + 9, 0.1, done=True)

    r = _rec(url, "POST", "/cameras/tuin/pins", json={"from": start, "to": start + 60, "note": "x"})
    assert r.status_code == 200, r.text
    pin = r.json()
    assert pin["note"] == "x" and pin["start"] == start
    for bad in ({"from": start}, {"from": start, "to": start - 1}, {"from": 0, "to": 40 * 86400}):
        r = _rec(url, "POST", "/cameras/tuin/pins", json=bad)
        assert r.status_code == 400 and r.json()["error"] == "invalid"
    assert _rec(url, "POST", "/cameras/weg/pins", json={"from": 1, "to": 2}).status_code == 404

    tl = _rec(url, "GET", "/cameras/tuin/timeline", params={"from": start - 60, "to": now}).json()
    assert [p["id"] for p in tl["pins"]] == [pin["id"]]
    h = _rec(url, "GET", "/cameras/tuin/hours").json()
    assert h["bytes"] == 700 and h["retention_days"] == 5 and h["pins"][0]["id"] == pin["id"]
    assert sum(r["segments"] for r in h["hours"]) == 1

    # Vastgezet: verwijderen laat het staan; losgemaakt gaat het weg
    r = _rec(url, "POST", "/cameras/tuin/delete", json={"from": start - 60, "to": now - 60})
    assert r.json() == {"deleted": 0, "bytes": 0, "pinned": 1, "open": 0, "events": 0}
    assert seg.exists()
    assert _rec(url, "DELETE", f"/cameras/tuin/pins/{pin['id']}").json() == {"ok": True}
    assert _rec(url, "DELETE", f"/cameras/tuin/pins/{pin['id']}").status_code == 404
    rec.janitor.bytes["tuin"] = 700
    r = _rec(url, "POST", "/cameras/tuin/delete", json={"from": start - 60, "to": now - 60})
    assert r.json() == {"deleted": 1, "bytes": 700, "pinned": 0, "open": 0, "events": 1}
    assert rec.janitor.bytes["tuin"] == 0  # /status zegt het meteen, niet pas na de ronde
    assert not seg.exists() and rec.events.get(eid) is None
    r = _rec(url, "GET", "/cameras/tuin/clip.mp4", params={"from": start, "to": start + 60})
    assert r.status_code == 404 and r.json()["error"] == "no_recording"
    r = _rec(url, "GET", "/cameras/tuin/clip.mp4", params={"from": 0, "to": 2 * 86400})
    assert r.status_code == 400


@pytest.fixture(scope="module")
def mp4() -> bytes:
    """Een stuk zoals de opnemer het schrijft (gefragmenteerde mp4, 2 s), met de echte ffmpeg."""
    import shutil
    import subprocess

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg ontbreekt")
    out = subprocess.run(
        [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "testsrc=duration=2:size=160x120:rate=10", "-c:v", "libx264", "-g", "10",
         "-pix_fmt", "yuv420p", "-movflags", "+frag_keyframe+empty_moov+default_base_moof",
         "-f", "mp4", "pipe:1"],
        capture_output=True, check=True, timeout=60,
    )  # fmt: skip
    return out.stdout


def _duration(path: Path) -> float:
    import shutil
    import subprocess

    probe = shutil.which("ffprobe")
    assert probe is not None
    out = subprocess.run(
        [probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, check=True, text=True, timeout=30,
    )  # fmt: skip
    return float(out.stdout.strip())


def test_clip_met_ffmpeg(recorder, mp4, monkeypatch, tmp_path):
    import shutil

    rec, url = recorder
    monkeypatch.setattr(op, "FFMPEG", shutil.which("ffmpeg"))
    rec.store.save({"cameras": [{"id": "tuin", "url": "rtsp://x/"}]})
    start = time.time() - 900 - time.time() % 60
    for i in range(2):
        p = _segment(op.DATA, "tuin", start + 2 * i, seconds=2)
        p.write_bytes(mp4)
        import os

        os.utime(p, (start + 2 * i + 2, start + 2 * i + 2))

    # Eén stuk: rechtstreeks, met Range
    r = _rec(url, "GET", "/cameras/tuin/clip.mp4", params={"from": start, "to": start + 1})
    assert r.status_code == 200 and r.content == mp4 and r.headers["accept-ranges"] == "bytes"
    # Twee stukken: achter elkaar, zonder hercoderen
    r = _rec(url, "GET", "/cameras/tuin/clip.mp4", params={"from": start, "to": start + 4})
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    out = tmp_path / "clip.mp4"
    out.write_bytes(r.content)
    assert _duration(out) == pytest.approx(4.0, abs=0.3)
    assert not any((op.DATA / "tmp").iterdir())  # de lijst voor ffmpeg is weer weg
    r = _rec(url, "HEAD", "/cameras/tuin/clip.mp4", params={"from": start, "to": start + 4})
    assert r.status_code == 200 and r.content == b""


# --- de app met een echte opnemer (in dit proces, zonder ffmpeg) -------------------------------


@pytest.fixture
def recorder(data, monkeypatch):
    monkeypatch.setattr(op, "TOKEN", TOKEN)
    monkeypatch.setattr(op.Supervisor, "apply", lambda self: None)
    rec = op.App()
    server = ThreadingHTTPServer(("127.0.0.1", 0), op.make_handler(rec))
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    camera.forget()
    yield rec, f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    camera.forget()


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def _aan(client, headers, url):
    assert (await client.get(f"{API}/cameras", headers=headers)).status_code == 404  # uit
    r = await client.post(f"{PLUGINS}/camera/enable", headers=headers)
    assert r.status_code == 200, r.text
    values = {"recorder_url": url, "token": TOKEN}
    r = await client.put(f"{PLUGINS}/camera/options", json={"values": values}, headers=headers)
    assert r.status_code == 200, r.text


async def test_camera_beheer_tijdlijn_en_beelden(client, admin, settings, rt, recorder):
    rec, url = recorder
    headers, _ = admin
    await _aan(client, headers, url)
    cams = {
        "cameras": [
            {"id": "voordeur", "name": "Voordeur", "url": "rtsp://u:pw@10.0.0.5/s", "notify": True},
            {"id": "tuin", "url": "rtsp://10.0.0.6/s", "visible_to_all": True},
        ]
    }
    r = await client.put(f"{ADMIN_API}/config", json=cams, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["cameras"][0]["url"] == "rtsp://u:***@10.0.0.5/s"
    bad = await client.put(f"{ADMIN_API}/config", json={"cameras": [{"id": "x"}]}, headers=headers)
    assert bad.status_code == 400 and bad.json()["detail"]["code"] == "camera_invalid"

    r = await client.get(f"{API}/cameras", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert [c["id"] for c in body["cameras"]] == ["voordeur", "tuin"]
    key = body["key"]

    # Een gewone gebruiker ziet alleen "voor iedereen", een gast niets
    bas, _ = await person(client, headers, "bas@example.nl")
    gijs, _ = await person(client, headers, "gijs@example.nl", role="guest")
    assert [
        c["id"] for c in (await client.get(f"{API}/cameras", headers=bas)).json()["cameras"]
    ] == ["tuin"]
    assert (await client.get(f"{API}/cameras", headers=gijs)).json()["cameras"] == []
    now = time.time()
    r = await client.get(
        f"{API}/cameras/voordeur/timeline", params={"from": now - 3600, "to": now}, headers=bas
    )
    assert r.status_code == 404

    seg = _segment(op.DATA, "voordeur", now - 600 - now % 60, size=5000)
    eid = rec.events.start("voordeur", now - 590, 0.05)
    rec.events.update(eid, now - 580, 0.08, done=True)
    (op.DATA / "events" / "voordeur").mkdir(parents=True, exist_ok=True)
    (op.DATA / "events" / "voordeur" / f"{eid}.jpg").write_bytes(b"\xff\xd8jpg")
    r = await client.get(
        f"{API}/cameras/voordeur/timeline", params={"from": now - 3600, "to": now}, headers=headers
    )
    assert r.status_code == 200, r.text
    tl = r.json()
    assert len(tl["segments"]) == 1 and tl["events"][0]["id"] == eid
    name = tl["segments"][0]["name"]

    r = await client.get(
        f"{API}/media/{key}/voordeur/segments/{name}", headers={"Range": "bytes=0-99"}
    )
    assert r.status_code == 206 and len(r.content) == 100
    assert r.headers["content-range"] == "bytes 0-99/5000"
    r = await client.get(f"{API}/media/{key}/voordeur/events/{eid}.jpg")
    assert r.status_code == 200 and r.content == b"\xff\xd8jpg"
    assert (await client.get(f"{API}/media/{key}/voordeur/live.jpg")).status_code == 404
    assert (await client.get(f"{API}/media/vals/voordeur/live.jpg")).status_code == 403
    # Met de sessie (de assistent: camera_beeld), alleen een camera die je mag zien
    (op.DATA / "live").mkdir(parents=True, exist_ok=True)
    (op.DATA / "live" / "voordeur.jpg").write_bytes(b"\xff\xd8live")
    r = await client.get(f"{API}/cameras/voordeur/live.jpg", headers=headers)
    assert r.status_code == 200 and r.content == b"\xff\xd8live"
    assert r.headers["content-type"] == "image/jpeg"
    r = await client.get(f"{API}/cameras/voordeur/live.jpg", headers=bas)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "camera_not_found"
    assert (await client.get(f"{API}/cameras/voordeur/live.jpg")).status_code == 401
    assert (
        await client.get(f"{API}/cameras/Voor..deur/live.jpg", headers=headers)
    ).status_code == 404
    # De tijdlijn ook met tijdstippen in ISO 8601 (een model rekent slecht in Unix-seconden)
    iso = {
        "from": datetime.fromtimestamp(now - 3600, UTC).isoformat(),
        "to": datetime.fromtimestamp(now, UTC).isoformat().replace("+00:00", "Z"),
    }
    r = await client.get(f"{API}/cameras/voordeur/timeline", params=iso, headers=headers)
    assert r.status_code == 200 and r.json()["events"][0]["id"] == eid
    r = await client.get(
        f"{API}/cameras/voordeur/timeline", params={"from": "gisteren", "to": now}, headers=headers
    )
    assert r.status_code == 422 and r.json()["detail"]["params"]["field"] == "query.from"
    bas_key = (await client.get(f"{API}/cameras", headers=bas)).json()["key"]
    r = await client.get(f"{API}/media/{bas_key}/voordeur/segments/{name}")
    assert r.status_code == 404
    assert seg.exists()

    # Stand en beheer: alleen de beheerder
    assert (await client.get(f"{ADMIN_API}/status", headers=bas)).status_code == 403
    st = (await client.get(f"{ADMIN_API}/status", headers=headers)).json()
    assert set(st["cameras"]) == {"voordeur", "tuin"} and st["disk"]["total"] > 0

    # Fout token: een duidelijke fout
    values = {"recorder_url": url, "token": "fout-token-fout-token"}
    await client.put(f"{PLUGINS}/camera/options", json={"values": values}, headers=headers)
    camera.forget()
    r = await client.get(f"{ADMIN_API}/config", headers=headers)
    assert r.status_code == 502 and r.json()["detail"]["code"] == "camera_token"


async def test_melding_bij_beweging(client, admin, settings, rt, recorder):
    rec, url = recorder
    headers, _ = admin
    await _aan(client, headers, url)
    cams = {"cameras": [{"id": "voordeur", "name": "Voordeur", "url": "rtsp://x/", "notify": True},
                        {"id": "stil", "url": "rtsp://y/"}]}  # fmt: skip
    assert (await client.put(f"{ADMIN_API}/config", json=cams, headers=headers)).status_code == 200
    rec.events.start("voordeur", time.time() - 100, 0.1)  # van vóór de plugin: geen melding

    async def count() -> int:
        async with maker(settings)() as s:
            rows = (
                await s.scalars(select(Notification).where(Notification.kind == "camera"))
            ).all()
            return len(rows)

    await camera.poll_once(settings)
    assert await count() == 0
    rec.events.start("stil", time.time(), 0.1)
    rec.events.start("voordeur", time.time(), 0.1)
    rec.events.start("voordeur", time.time(), 0.1)  # binnen COOLDOWN_S: één melding
    await camera.poll_once(settings)
    async with maker(settings)() as s:
        n = (await s.scalars(select(Notification).where(Notification.kind == "camera"))).all()
    assert len(n) == 1 and n[0].params["camera"] == "Voordeur"
    assert n[0].link.startswith("/camera?c=voordeur&t=")
    await camera.poll_once(settings)
    assert await count() == 1


# --- onbereikbaar (bugfixronde 8/12 punt 11) ---------------------------------------------------


def test_onbereikbaar_volgen():
    cams = [
        {"id": "voordeur", "name": "Voordeur", "enabled": True},
        {"id": "uit", "name": "Uit", "enabled": False},
    ]
    now = 1_000_000.0

    def status(down_since, at=now, reason=""):
        return {
            "now": at,
            "cameras": {"voordeur": {"down_since": down_since, "reason": reason}, "uit": {}},
        }

    # Net weg: onthouden, nog geen melding (een herstart van de camera is er geen)
    down, alerts = camera.track(cams, status(now - 100), {}, now)
    assert down == {"voordeur": {"since": now - 100, "sent": False}} and alerts == []
    # Na NOTIFY_AFTER_S: één melding, met de reden
    later = now + 250
    down, alerts = camera.track(cams, status(now - 100, later, "ffmpeg: 401"), down, later)
    assert down["voordeur"]["sent"] and len(alerts) == 1
    cam, params = alerts[0]
    assert cam["id"] == "voordeur" and params == {"since": now - 100, "reason": "ffmpeg: 401"}
    down, alerts = camera.track(cams, status(now - 100, later + 30), down, later + 30)
    assert alerts == []
    # Terug: "weer bereikbaar", en de stand is leeg
    down, alerts = camera.track(cams, status(None, later + 60), down, later + 60)
    assert down == {} and alerts == [(cams[0], {"state": "resolved", "since": now - 100})]
    # Terug vóór de melding: niets
    down, _ = camera.track(cams, status(now), {}, now)
    down, alerts = camera.track(cams, status(None, now + 10), down, now + 10)
    assert down == {} and alerts == []

    # De opnemer zelf weg: zijn eigen melding; wat we van de camera's wisten, blijft
    known = {"voordeur": {"since": now - 50, "sent": False}}
    down, alerts = camera.track(cams, None, known, now)
    assert down == {camera.RECORDER: {"since": now, "sent": False}, **known} and alerts == []
    down, alerts = camera.track(cams, None, down, now + camera.NOTIFY_AFTER_S)
    assert alerts == [(None, {"since": now, "reason": ""})]
    down, alerts = camera.track(cams, status(None, now + 400), down, now + 400)
    assert alerts == [(None, {"state": "resolved", "since": now})] and down == {}

    # De klok van de opnemer loopt 1000 s achter: zijn tijden naar de onze
    down, _ = camera.track(cams, status(now - 1000 - 400, now - 1000), {}, now)
    assert down["voordeur"]["since"] == pytest.approx(now - 400)


def test_onbereikbaar_bij_een_oude_opnemer():
    """Opnemer 1.0 zegt niet zelf wie weg is: het laatste live beeld beslist."""
    now = 5000.0
    assert camera.offline_since({"live_at": now - 10}, now) is None
    assert camera.offline_since({"live_at": now - 600}, now) == now - 600
    assert camera.offline_since({"recording": False}, now) == 0.0  # nooit beeld gehad
    assert camera.offline_since({"down_since": None, "live_at": now - 600}, now) is None
    assert camera.offline_since({"down_since": now - 70}, now) == now - 70


async def test_melding_onbereikbaar(client, admin, settings, rt, recorder, monkeypatch):
    from app import notify_text

    _, url = recorder
    headers, _ = admin
    await _aan(client, headers, url)
    cams = {"cameras": [{"id": "voordeur", "name": "Voordeur", "url": "rtsp://x/"}]}
    assert (await client.put(f"{ADMIN_API}/config", json=cams, headers=headers)).status_code == 200
    # De camera geeft geen beeld (in deze test draait er geen ffmpeg): op de pagina onbereikbaar
    body = (await client.get(f"{API}/cameras", headers=headers)).json()
    assert body["cameras"][0]["offline"] is True

    async def alerts() -> list[Notification]:
        async with maker(settings)() as s:
            q = select(Notification).where(Notification.kind == "camera_offline")
            return list((await s.scalars(q.order_by(Notification.at))).all())

    monkeypatch.setattr(camera, "NOTIFY_AFTER_S", 0.0)
    monkeypatch.setattr(camera, "_status_at", 0.0)
    await camera.poll_once(settings)
    got = await alerts()
    assert len(got) == 1 and got[0].params["camera"] == "Voordeur"
    assert got[0].params["id"] == "voordeur" and got[0].link == "/camera?c=voordeur"
    since = datetime.fromisoformat(got[0].params["since"])
    assert since.tzinfo is not None and abs(since.timestamp() - time.time()) < 60
    key, text = notify_text.text("camera_offline", got[0].params)
    assert key == "camera_offline" and text.startswith("Camera Voordeur onbereikbaar sinds ")
    # Nog steeds weg: geen tweede melding
    monkeypatch.setattr(camera, "_status_at", 0.0)
    await camera.poll_once(settings)
    assert len(await alerts()) == 1
    # De opnemer zelf weg: zijn eigen melding (en poll_once geeft de fout door aan watch)
    monkeypatch.setattr(camera, "_status_at", 0.0)
    values = {"recorder_url": f"http://127.0.0.1:{_closed_port()}", "token": TOKEN}
    await client.put(f"{PLUGINS}/camera/options", json={"values": values}, headers=headers)
    camera.forget()
    with pytest.raises(HTTPException):
        await camera.poll_once(settings)
    got = await alerts()
    assert len(got) == 2 and got[1].params.get("recorder") is True and got[1].link == "/camera"
    assert notify_text.text("camera_offline", got[1].params, "en")[1].startswith(
        "The camera recorder is unreachable since "
    )
    assert notify_text.text("camera_offline", {"recorder": True, "state": "resolved"})[1] == (
        "De camera-opnemer is weer bereikbaar"
    )


# --- opnames beheren (Jonas 8-12, opnemer 1.2.0) ------------------------------------------------


def test_versie_van_de_opnemer():
    assert camera.supports("1.2.0") and camera.supports("1.10.0") and camera.supports("2.0")
    assert camera.supports(op.VERSION)
    for old in ("1.1.0", "1.0", "", None, "onbekend"):
        assert not camera.supports(old), old


def test_naam_van_een_clip():
    from app import camera_clip

    start = datetime(2026, 12, 8, 7, 10, tzinfo=UTC).timestamp()  # 08:10 in Brussel
    assert camera_clip.clip_name("Voordeur", start, start + 600, "Europe/Brussels") == (
        "Voordeur 08-12-2026 08.10-08.20.mp4"
    )
    assert camera_clip.clip_name("Tuin/achter", start, start + 86400, "Europe/Brussels") == (
        "Tuin-achter 08-12-2026 08.10-09-12-2026 08.10.mp4"
    )
    assert camera_clip.clip_name(" ../ ", start, start + 60, "Europe/Brussels").startswith(
        "Camera 08-12-2026"
    )


async def test_opnames_beheren(client, admin, settings, rt, recorder):
    from app import camera_clip, jobs
    from tests.test_files import mkdir, root

    rec, url = recorder
    headers, _ = admin
    await _aan(client, headers, url)
    cams = {
        "cameras": [
            {"id": "voordeur", "name": "Voordeur", "url": "rtsp://10.0.0.5/s", "retention_days": 9},
            {"id": "tuin", "url": "rtsp://10.0.0.6/s", "visible_to_all": True},
        ]
    }
    assert (await client.put(f"{ADMIN_API}/config", json=cams, headers=headers)).status_code == 200
    bas, _ = await person(client, headers, "bas@example.nl")
    now = time.time()
    start = now - 1200 - now % 60
    one = _segment(op.DATA, "voordeur", start, size=5000)
    two = _segment(op.DATA, "voordeur", start + 60, size=3000)

    # De lijst: per camera schijfgebruik en bewaartijd, de schijf, en of beheren kan
    body = (await client.get(f"{API}/cameras", headers=headers)).json()
    assert body["manage"] is True and body["disk"]["total"] > 0 and body["disk"]["free"] > 0
    voordeur = body["cameras"][0]
    assert voordeur["retention_days"] == 9 and isinstance(voordeur["bytes"], int)
    key = body["key"]

    # Per uur (voor de lijst per dag); niet voor wie de camera niet ziet
    r = await client.get(f"{API}/cameras/voordeur/hours", headers=headers)
    assert r.status_code == 200, r.text
    h = r.json()
    assert h["bytes"] == 8000 and h["retention_days"] == 9
    assert sum(x["segments"] for x in h["hours"]) == 2
    assert (await client.get(f"{API}/cameras/voordeur/hours", headers=bas)).status_code == 404

    # Downloaden: één stuk rechtstreeks, met een naam als bestand
    r = await client.get(
        f"{API}/media/{key}/voordeur/clip.mp4",
        params={"from": start, "to": start + 30, "download": 1},
    )
    assert r.status_code == 200, r.text
    assert r.content == one.read_bytes()
    zone = camera._zone(settings.timezone)
    when = datetime.fromtimestamp(start, zone)
    assert f"Voordeur {when:%d-%m-%Y %H.%M}-" in r.headers["content-disposition"]
    assert r.headers["content-disposition"].startswith("attachment;")
    r = await client.get(
        f"{API}/media/{key}/voordeur/clip.mp4", params={"from": start + 30, "to": start}
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "camera_period"
    r = await client.get(
        f"{API}/media/{key}/voordeur/clip.mp4", params={"from": now - 9000, "to": now - 8000}
    )
    assert r.status_code == 404 and r.json()["detail"]["code"] == "camera_no_recording"

    # Naar Bestanden: een taak, daarna het bestand en een melding met een link
    top = (await root(client, headers))["folder"]["id"]
    folder = await mkdir(client, headers, top, "Camera")
    copy = {"from": start, "to": start + 30, "folder_id": folder}
    r = await client.post(f"{API}/cameras/voordeur/copy", json=copy, headers=headers)
    assert r.status_code == 202, r.text
    name = r.json()["name"]
    assert name.startswith("Voordeur ") and name.endswith(".mp4")
    # Dezelfde vraag nog eens: geen tweede taak
    await client.post(f"{API}/cameras/voordeur/copy", json=copy, headers=headers)
    async with maker(settings)() as session:
        types = (await session.scalars(select(Job.type))).all()
        assert types.count(camera_clip.TYPE) == 1
    await jobs.run_pending(settings)
    listing = await client.get(f"/api/v1/files/{folder}/children", headers=headers)
    rows = listing.json()["children"]
    assert [x["name"] for x in rows] == [name]
    node = rows[0]["id"]
    r = await client.get(f"/api/v1/files/{node}/content", headers=headers)
    assert r.content == one.read_bytes()
    async with maker(settings)() as session:
        note = (
            await session.scalars(select(Notification).where(Notification.kind == "task"))
        ).one()
        assert note.params == {"task": "camera", "state": "done", "title": name}
        assert note.link == f"/map/{folder}?bestand={node}"

    # Wat niet kan, zegt de API meteen
    bad = {**copy, "from": now - 9000, "to": now - 8000}
    r = await client.post(f"{API}/cameras/voordeur/copy", json=bad, headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "camera_no_recording"
    r = await client.post(f"{API}/cameras/voordeur/copy", json=copy, headers=bas)
    assert r.status_code == 404  # bas ziet de voordeur niet
    r = await client.post(
        f"{API}/cameras/tuin/copy", json={**copy, "to": start + 2 * 86400}, headers=bas
    )
    assert r.status_code == 422 and r.json()["detail"]["code"] == "camera_period"

    # Vastzetten en verwijderen: alleen de beheerder
    period = {"from": start - 60, "to": now - 60}
    r = await client.post(f"{ADMIN_API}/cameras/voordeur/pins", json=period, headers=bas)
    assert r.status_code == 403
    r = await client.post(
        f"{ADMIN_API}/cameras/voordeur/pins",
        json={"from": start, "to": start + 60, "note": " Inbraak "},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    pin = r.json()
    assert pin["note"] == "Inbraak"
    tl = await client.get(
        f"{API}/cameras/voordeur/timeline", params={"from": start - 60, "to": now}, headers=headers
    )
    assert [p["id"] for p in tl.json()["pins"]] == [pin["id"]]
    r = await client.post(f"{ADMIN_API}/cameras/voordeur/delete", json=period, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == 1 and r.json()["pinned"] == 1
    assert one.exists() and not two.exists()
    r = await client.delete(f"{ADMIN_API}/cameras/voordeur/pins/{pin['id']}", headers=headers)
    assert r.status_code == 200
    r = await client.delete(f"{ADMIN_API}/cameras/voordeur/pins/{pin['id']}", headers=headers)
    assert r.status_code == 404 and r.json()["detail"]["code"] == "camera_pin_not_found"
    r = await client.post(f"{ADMIN_API}/cameras/voordeur/delete", json=period, headers=headers)
    assert r.json()["deleted"] == 1 and not one.exists()
    r = await client.post(f"{ADMIN_API}/cameras/x!/delete", json=period, headers=headers)
    assert r.status_code == 404

    # Intussen opgeruimd: de taak mislukt met een reden, en de laatste poging geeft een melding
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]
    payload = {
        "user": me,
        "camera": "voordeur",
        "name": name,
        "from": start,
        "to": start + 30,
        "folder": folder,
    }
    with pytest.raises(jobs.JobError, match="Geen opnames meer"):
        await camera_clip.run(settings, payload)
    await camera_clip.dead(settings, payload, "Geen opnames meer in dat stuk")
    async with maker(settings)() as session:
        failed = (
            await session.scalars(
                select(Notification).where(Notification.kind == "task").order_by(Notification.at)
            )
        ).all()[-1]
        assert failed.params["state"] == "failed" and failed.params["task"] == "camera"
        assert failed.link == "/camera?c=voordeur"
