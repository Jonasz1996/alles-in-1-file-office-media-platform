"""Plugin sync (docs/synchroniseren.md): de losse onderdelen (apparaat-ID, BEP-berichten,
versievectoren, negeerpatronen, LZ4, QR-code, conflictnamen) en de API. Tegen een echte
Syncthing: tests/test_sync_syncthing.py."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app import plugins
from app.main import app
from app.models import Setting, SyncFolder
from app.plugins import catalog, runtime
from app.sync import ident, lz4, proto, qr, store
from app.sync.engine import (
    IGNORED_KEY,
    STATUS_KEY,
    auto_addresses,
    parse_address,
    write_setting,
)
from app.sync.folder import conflict_name, global_of, have
from app.sync.ignore import Matcher
from tests.factories import code_of, maker
from tests.test_shares import person

pytestmark = pytest.mark.anyio
API = "/api/v1/sync"
FORMATTED = "P56IOI7-MZJNU2Y-IQGDREY-DM2MGTI-MGL3BXN-PQ6W5BM-TBBZ4TJ-XZWICQ2"


# -- los -------------------------------------------------------------------------------------------


def test_apparaat_id():
    raw = ident.parse_id(FORMATTED)
    assert ident.format_id(raw) == FORMATTED
    for variant in (
        "P56IOI7MZJNU2YIQGDREYDM2MGTIMGL3BXNPQ6W5BMTBBZ4TJXZWICQ2",
        "p56ioi7-mzjnu2y-iqgdrey-dm2mgti-mgl3bxn-pq6w5bm-tbbz4tj-xzwicq2",
        "P56IOI7 MZJNU2Y IQGDREY DM2MGTI MGL3BXN PQ6W5BM TBBZ4TJ XZWICQ2",
        "P56IOI7MZJNU2IQGDREYDM2MGTMGL3BXNPQ6W5BTBBZ4TJXZWICQ",  # zonder controletekens
    ):
        assert ident.parse_id(variant) == raw, variant
    with pytest.raises(ident.BadDeviceId):
        ident.parse_id(FORMATTED.replace("P56", "P57"))
    with pytest.raises(ident.BadDeviceId):
        ident.parse_id("kort")
    # Een nieuw certificaat: het ID is de SHA-256 ervan, en de sleutel hoort erbij
    cert, key = ident.new_certificate()
    raw = ident.check_pair(cert, key)
    assert len(raw) == 32 and ident.parse_id(ident.format_id(raw)) == raw
    other_cert, _ = ident.new_certificate()
    with pytest.raises(ident.BadDeviceId):
        ident.check_pair(other_cert, key)
    assert len(ident.short_text(ident.short_id(raw))) == 7


def test_berichten_heen_en_terug():
    fi = proto.FileInfo(
        name="map/é.txt", size=300_000, modified_s=1_700_000_000, modified_ns=123_456_000,
        modified_by=0xFEDCBA9876543210, version={1: 5, 0xFEDCBA9876543210: 7}, sequence=42,
        block_size=proto.MIN_BLOCK,
        blocks=[proto.Block(0, proto.MIN_BLOCK, b"a" * 32), proto.Block(proto.MIN_BLOCK,
                                                                         300_000 - proto.MIN_BLOCK,
                                                                         b"b" * 32)],
    )  # fmt: skip
    back = proto.FileInfo.decode(fi.encode())
    assert back == fi
    cc = proto.ClusterConfig([
        proto.Folder("abcde-fghij", "Foto's", proto.SEND_ONLY, devices=[
            proto.Device(b"x" * 32, "telefoon", ["dynamic", "tcp://1.2.3.4:22000"],
                         max_sequence=9, index_id=(1 << 64) - 5),
        ]),
    ])  # fmt: skip
    assert proto.ClusterConfig.decode(cc.encode()) == cc
    idx = proto.Index("abcde-fghij", [fi])
    assert proto.Index.decode(idx.encode()) == idx
    req = proto.Request(7, "f", "a/b", 131072, 131072, b"h" * 32, block_no=1)
    assert proto.Request.decode(req.encode()) == req
    # Onbekende velden worden overgeslagen
    extra = fi.encode() + proto.W().int(99, 5).str(98, "x").done()
    assert proto.FileInfo.decode(extra) == fi


def test_versievectoren():
    a, b = {1: 1, 2: 1}, {1: 1, 2: 2}
    assert proto.compare(a, a) == proto.EQUAL
    assert proto.compare(b, a) == proto.GREATER
    assert proto.compare(a, b) == proto.LESSER
    c = {1: 2, 2: 1}
    assert proto.concurrent(proto.compare(b, c))
    assert proto.compare(proto.merged(b, c), c) == proto.GREATER
    assert proto.updated({1: 5}, 1, 3) == {1: 6}
    assert proto.updated({1: 5}, 1, 100) == {1: 100}


def _row(device, version, *, deleted=False, ms=0, invalid=False):
    return store.Row(device=device, name="a", type=0, size=1, modified_s=ms, modified_ns=0,
                     modified_by=0, version=version, deleted=deleted, invalid=invalid,
                     sequence=1, block_size=0, blocks_hash=b"")  # fmt: skip


def test_globale_versie_en_conflicten():
    old, new = _row("x", {1: 1}), _row("y", {1: 1, 2: 1})
    assert global_of({"x": old, "y": new}) is new
    # Gelijktijdig: de jongste wijziging wint; wijzigen wint van verwijderen
    left, right = _row("x", {1: 2}, ms=10), _row("y", {2: 2}, ms=20)
    assert global_of({"x": left, "y": right}) is right
    gone = _row("y", {2: 3}, deleted=True, ms=30)
    assert global_of({"x": left, "y": gone}) is left
    # Ongeldig telt niet mee
    assert global_of({"x": old, "y": _row("y", {9: 9}, invalid=True)}) is old
    assert have(None, gone) and not have(None, left) and have(left, left)


def test_negeerpatronen():
    # De eerste regel die past, beslist: de uitzondering staat dus voor *.tmp
    m = Matcher(
        "// commentaar\n!belangrijk.tmp\n*.tmp\n/alleen-hier\n(?i)THUMBS.db\nfoto's/**/cache\n"
    )
    assert m.ignored("a.tmp") and m.ignored("map/b.tmp")
    assert not m.ignored("belangrijk.tmp")
    assert m.ignored("alleen-hier") and m.ignored("alleen-hier/x")
    assert not m.ignored("sub/alleen-hier")
    assert m.ignored("thumbs.db") and m.ignored("x/Thumbs.DB")
    assert m.ignored("foto's/2024/cache") and m.ignored("foto's/2024/cache/x.jpg")
    assert m.ignored(".stfolder") and m.ignored("a/.stversions/x")
    assert not m.ignored("gewoon.txt")


def test_lz4():
    data = b"hallo " * 100
    assert lz4.decompress(lz4.compress_literal(data), len(data)) == data
    # Letterlijk "abc", dan 9 bytes terug vanaf 3 terug (overlappend): "abcabcabcabc"
    block = bytes([0x35]) + b"abc" + bytes([3, 0])
    assert lz4.decompress(block, 12) == b"abcabcabcabc"
    with pytest.raises(lz4.Lz4Error):
        lz4.decompress(block, 11)


def test_qr_code():
    modules = qr.encode(FORMATTED)
    assert len(modules) == 37  # versie 5
    assert modules[0][:7] == [True] * 7  # zoekpatroon
    svg = qr.svg(FORMATTED)
    assert svg.startswith("<svg") and 'viewBox="0 0 45 45"' in svg


def test_conflictnaam_en_adressen():
    from datetime import UTC, datetime

    t = datetime(2026, 12, 7, 10, 11, 12, tzinfo=UTC)
    short = ident.short_id(ident.parse_id(FORMATTED))
    tag = ident.short_text(short)
    assert conflict_name("a.txt", short, t) == f"a.sync-conflict-20261207-101112-{tag}.txt"
    assert conflict_name("x.tar.gz", short, t).endswith(f"-{tag}.gz")
    assert conflict_name("noext", short, t) == f"noext.sync-conflict-20261207-101112-{tag}"
    assert parse_address("tcp://192.168.1.5:22001") == ("192.168.1.5", 22001)
    assert parse_address("tcp://nas.local") == ("nas.local", 22000)
    assert parse_address("tcp6://[fe80::1]:22000") == ("fe80::1", 22000)
    assert parse_address("quic://1.2.3.4:22000") is None
    assert parse_address("dynamic") == ("dynamic", 22000)  # geen schema: een hostnaam


async def test_adres_voor_je_apparaten_automatisch(settings):
    """Jonas 8-12: poort en VIP voorinvullen. Eerst PLATFORM_LAN_ADDRESS (het VIP), dan het
    Extern adres van NFS of FTP, dan het IP in de adresbalk; een domeinnaam niet (die gaat via
    Nginx Proxy Manager), loopback ook niet."""
    state = plugins.effective({})
    assert auto_addresses(settings, state, "media.jbogaert.be") == ""
    assert auto_addresses(settings, state, "127.0.0.1") == ""
    assert auto_addresses(settings, state, None) == ""
    assert auto_addresses(settings, state, "192.168.10.145") == "tcp://192.168.10.145:22000"
    assert auto_addresses(settings, state, "[fd00::5]") == "tcp://[fd00::5]:22000"
    state = plugins.effective({
        "nas-ftp": {"options": {"public_ip": "10.0.0.6"}},
        "sync": {"options": {"port": 22001}},
    })  # fmt: skip
    assert auto_addresses(settings, state, "192.168.10.145") == "tcp://10.0.0.6:22001"
    state["nas-nfs"]["options"] = {"address": "10.0.0.5"}
    assert auto_addresses(settings, state, "media.jbogaert.be") == "tcp://10.0.0.5:22001"
    vip = settings.model_copy(update={"lan_address": "192.168.10.145"})
    assert auto_addresses(vip, state, "media.jbogaert.be") == "tcp://192.168.10.145:22001"


def test_in_de_catalogus():
    p = catalog.by_id()["sync"]
    assert p.builtin and not p.default_on and p.migrations == ("0053",)
    assert p.tasks == ("app.sync.engine:serve",) and p.routers == ("app.routers.sync:router",)
    assert {o.key for o in p.options} == {"port", "device_name", "addresses", "local_discovery"}


# -- de API ----------------------------------------------------------------------------------------


@pytest.fixture
async def mounted(settings, client):
    rt = runtime.Runtime(app, settings)
    rt._mount(catalog.by_id()["sync"])
    yield
    rt._unmount("sync")


async def test_apparaten_en_mappen(client, admin, settings, mounted):
    h, _ = admin
    ov = (await client.get(API, headers=h)).json()
    assert ov["running"] is False and ov["devices"] == [] and ov["is_admin"]
    # Geen adres ingevuld en het VIP onbekend (de test draait op "test"): niets voorgesteld;
    # wie het platform via zijn IP opent, krijgt dat IP met de poort
    assert ov["addresses"] == []
    ov = (await client.get(f"http://192.168.10.145{API}", headers=h)).json()
    assert ov["addresses"] == ["tcp://192.168.10.145:22000"]
    # Beheer → Plugins toont het grijs in het lege veld; de poort staat er al (22000)
    body = (await client.get("http://192.168.10.145/api/v1/admin/plugins", headers=h)).json()
    sync = next(p for p in body["plugins"] if p["id"] == "sync")
    options = {o["key"]: o for o in sync["options"]}
    assert options["addresses"]["value"] == ""
    assert options["addresses"]["auto"] == "tcp://192.168.10.145:22000"
    assert options["port"]["value"] == 22000 and options["port"]["auto"] is None
    own = ov["device_id"]
    assert ident.parse_id(own)
    r = await client.get(f"{API}/qr.svg", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")

    r = await client.post(f"{API}/devices", headers=h, json={"device_id": "fout" * 14})
    assert r.status_code == 422 and code_of(r) == "sync_bad_device_id"
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": own})
    assert r.status_code == 422 and code_of(r) == "sync_own_device"
    r = await client.post(f"{API}/devices", headers=h,
                          json={"device_id": FORMATTED.lower(), "name": "Telefoon"})  # fmt: skip
    assert r.status_code == 201, r.text
    dev = r.json()
    assert dev["device_id"] == FORMATTED
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": FORMATTED})
    assert r.status_code == 409 and code_of(r) == "sync_device_exists"
    r = await client.post(f"{API}/devices", headers=h,
                          json={"device_id": ident.format_id(b"\x01" * 32),
                                "addresses": ["ftp://x"]})  # fmt: skip
    assert r.status_code == 422

    # Een map zonder gekozen map in Bestanden: Synchroniseren/<naam>
    other = ident.format_id(b"\x02" * 32)
    r = await client.post(f"{API}/folders", headers=h, json={"label": "Foto's", "devices": [other]})
    assert r.status_code == 422 and code_of(r) == "sync_unknown_device"
    r = await client.post(
        f"{API}/folders",
        headers=h,
        json={"label": "Foto's", "devices": [FORMATTED], "type": "sendonly"},
    )
    assert r.status_code == 201, r.text
    folder = r.json()
    assert len(folder["folder_id"]) == 11 and folder["folder_id"][5] == "-"
    ov = (await client.get(API, headers=h)).json()
    f = ov["folders"][0]
    assert f["path"] == "Synchroniseren/Foto's" and f["devices"] == [FORMATTED]
    assert f["type"] == "sendonly" and f["rescan_s"] == 60
    # Dezelfde map in Bestanden kan niet twee keer
    r = await client.post(f"{API}/folders", headers=h,
                          json={"label": "Nog eens", "node_id": f["node_id"]})  # fmt: skip
    assert r.status_code == 409 and code_of(r) == "sync_folder_used"
    # Hetzelfde map-ID ook niet
    r = await client.post(f"{API}/folders", headers=h,
                          json={"label": "X", "folder_id": folder["folder_id"]})  # fmt: skip
    assert r.status_code == 409 and code_of(r) == "sync_folder_taken"

    # Knoppen: overschrijven alleen bij verzenden, terugdraaien alleen bij ontvangen
    r = await client.post(f"{API}/folders/{folder['id']}/revert", headers=h)
    assert r.status_code == 409 and code_of(r) == "sync_not_receiveonly"
    r = await client.post(f"{API}/folders/{folder['id']}/override", headers=h)
    assert r.status_code == 204
    async with maker(settings)() as session:
        row = await session.scalar(select(SyncFolder))
        assert row.requested == "override"

    r = await client.put(
        f"{API}/folders/{folder['id']}",
        headers=h,
        json={"ignore": "*.tmp", "paused": True, "max_conflicts": -1},
    )
    assert r.status_code == 200, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["folders"][0]["ignore"] == "*.tmp" and ov["folders"][0]["paused"]

    # Een andere gebruiker ziet niets en mag niets
    oh, _ = await person(client, h, "ines@example.nl")
    ov2 = (await client.get(API, headers=oh)).json()
    assert ov2["devices"] == [] and ov2["folders"] == [] and not ov2["is_admin"]
    r = await client.put(f"{API}/folders/{folder['id']}", headers=oh, json={"paused": False})
    assert r.status_code == 404
    r = await client.delete(f"{API}/devices/{dev['id']}", headers=oh)
    assert r.status_code == 404
    gh, _ = await person(client, h, "gast@example.nl", role="guest")
    r = await client.get(API, headers=gh)
    assert r.status_code == 403 and code_of(r) == "guest"

    # Apparaat weg: ook uit de mappen
    r = await client.delete(f"{API}/devices/{dev['id']}", headers=h)
    assert r.status_code == 204
    ov = (await client.get(API, headers=h)).json()
    assert ov["devices"] == [] and ov["folders"][0]["devices"] == []
    r = await client.delete(f"{API}/folders/{folder['id']}", headers=h)
    assert r.status_code == 204
    assert (await client.get(API, headers=h)).json()["folders"] == []


async def test_wachtende_apparaten_en_mappen(client, admin, settings, mounted):
    h, _ = admin
    now = 1_765_000_000.0
    async with maker(settings)() as session:
        await write_setting(session, STATUS_KEY, {
            "at": 9e12, "node": "local", "name": "Platform", "port": 22000,
            "connections": {}, "folders": {},
            "pending_devices": {FORMATTED: {"name": "laptop", "address": "tcp://1.2.3.4:5",
                                            "client": "syncthing v2.0", "time": now}},
            "pending_folders": {FORMATTED: {"abcde-fghij": {"label": "Muziek", "time": now}}},
            "discovered": {},
        })  # fmt: skip
        await session.commit()
    ov = (await client.get(API, headers=h)).json()
    assert ov["running"] and [p["device_id"] for p in ov["pending_devices"]] == [FORMATTED]
    assert ov["pending_folders"] == []  # pas als het apparaat van jou is
    r = await client.post(f"{API}/devices", headers=h, json={"device_id": FORMATTED})
    assert r.status_code == 201, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["devices"][0]["name"] == "laptop"  # de naam uit de melding
    assert ov["pending_devices"] == []
    pf = ov["pending_folders"]
    assert [(p["folder_id"], p["label"]) for p in pf] == [("abcde-fghij", "Muziek")]
    r = await client.post(f"{API}/pending/folders/accept", headers=h,
                          json={"device_id": FORMATTED, "folder_id": "abcde-fghij",
                                "label": "Muziek", "type": "receiveonly"})  # fmt: skip
    assert r.status_code == 201, r.text
    ov = (await client.get(API, headers=h)).json()
    assert ov["pending_folders"] == []
    f = ov["folders"][0]
    assert (f["folder_id"], f["type"], f["path"]) == (
        "abcde-fghij",
        "receiveonly",
        "Synchroniseren/Muziek",
    )
    r = await client.post(f"{API}/pending/folders/ignore", headers=h,
                          json={"device_id": FORMATTED, "folder_id": "andere"})  # fmt: skip
    assert r.status_code == 204
    r = await client.post(f"{API}/pending/devices/ignore", headers=h,
                          json={"device_id": ident.format_id(b"\x03" * 32)})  # fmt: skip
    assert r.status_code == 204
    async with maker(settings)() as session:
        ignored = (await session.get(Setting, IGNORED_KEY)).value
    assert "andere" in ignored["folders"][FORMATTED] and len(ignored["devices"]) == 1


async def test_identiteit_overnemen(client, admin, settings, mounted):
    h, _ = admin
    before = (await client.get(API, headers=h)).json()["device_id"]  # maakt het eigen certificaat
    cert, key = ident.new_certificate()
    want = ident.format_id(ident.check_pair(cert, key))
    assert want != before
    oh, _ = await person(client, h, "ines@example.nl")
    r = await client.post(f"{API}/identity", headers=oh,
                          json={"cert": cert.decode(), "key": key.decode()})  # fmt: skip
    assert r.status_code == 403
    other_cert, _ = ident.new_certificate()
    r = await client.post(f"{API}/identity", headers=h,
                          json={"cert": other_cert.decode(), "key": key.decode()})  # fmt: skip
    assert r.status_code == 422 and code_of(r) == "sync_bad_identity"
    r = await client.post(f"{API}/identity", headers=h,
                          json={"cert": cert.decode(), "key": key.decode()})  # fmt: skip
    assert r.status_code == 200 and r.json()["device_id"] == want
    assert (await client.get(API, headers=h)).json()["device_id"] == want
    assert (settings.data_dir / "sync" / "cert.pem.oud").exists()
