"""Plugin navigatie (app/navigatie, routers/navigatie.py): PMTiles lezen/uitsnijden/serveren,
regio's installeren tegen een nep-wereldkaart, DATEX II, routes via een nep-Valhalla."""

from __future__ import annotations

import asyncio
import gzip
import json
from datetime import UTC, datetime

import httpx
import pytest

from app.main import app
from app.navigatie import dienst, net, regios, route, verkeer
from app.navigatie import pmtiles as P
from app.plugins import catalog, runtime

pytestmark = pytest.mark.anyio
API = "/api/v1/navigatie"


def test_manifest():
    p = catalog.by_id()["navigatie"]
    assert p.builtin and not p.default_on and p.migrations == ()
    assert p.routers == ("app.routers.navigatie:router",) and p.tasks == ()
    assert p.data_dirs == ("navigatie",) and p.menu == "thuis"


# --- tegel-ID's en gebieden ---


def test_tegel_ids_volgens_de_specificatie():
    assert [P.zxy_to_id(0, 0, 0), P.zxy_to_id(1, 0, 0), P.zxy_to_id(1, 0, 1)] == [0, 1, 2]
    assert [P.zxy_to_id(1, 1, 1), P.zxy_to_id(1, 1, 0), P.zxy_to_id(2, 0, 0)] == [3, 4, 5]
    for z in range(6):
        seen = set()
        for x in range(1 << z):
            for y in range(1 << z):
                t = P.zxy_to_id(z, x, y)
                assert P.id_to_zxy(t) == (z, x, y)
                seen.add(t)
        assert seen == set(range(P.zoom_base(z), P.zoom_base(z + 1)))
    assert P.id_to_zxy(P.zxy_to_id(15, 16634, 10946)) == (15, 16634, 10946)


def test_gebied_als_bereiken_klopt_met_tegel_voor_tegel():
    bb = regios.BE
    got: set[int] = set()
    for a, b in P.ranges_for([bb], 0, 10):
        got.update(range(a, b))
    want = set()
    for z in range(11):
        for x in range(P.lon_to_x(bb[0], z), P.lon_to_x(bb[2], z) + 1):
            for y in range(P.lat_to_y(bb[3], z), P.lat_to_y(bb[1], z) + 1):
                want.add(P.zxy_to_id(z, x, y))
    assert got == want
    # Op zoom 15 blijft het compact
    r = P.ranges_for([bb], 0, 15)
    assert len(r) < 2000 and 100_000 < P.Ranges(r).count() < 200_000


def test_mappen_heen_en_terug_met_bladen():
    import random

    rnd = random.Random(7)
    entries, tid, off = [], 0, 0
    for _ in range(60_000):
        ln = rnd.randint(1, 50_000)
        entries.append(P.Entry(tid, off, ln, rnd.randint(1, 3)))
        tid += entries[-1].run_length + rnd.randint(0, 5)
        off += ln + rnd.choice((0, 0, 7))
    root, leaves = P.build_directories(entries, P.C_GZIP)
    assert leaves and len(root) <= P.ROOT_MAX - P.HEADER_LEN
    back = []
    for e in P.parse_directory(gzip.decompress(root)):
        assert e.run_length == 0
        back += P.parse_directory(gzip.decompress(leaves[e.offset : e.offset + e.length]))
    assert back == entries


# --- een nep-wereldkaart ---


def tile_bytes(z: int, x: int, y: int) -> bytes:
    # Zee: dezelfde inhoud voor alle tegels met x+y even op zoom >= 4 (zoals Protomaps ontdubbelt)
    if z >= 4 and (x + y) % 7 == 0:
        return gzip.compress(b"zee", mtime=0)
    return gzip.compress(f"{z}/{x}/{y}".encode(), mtime=0)


def make_world(path, maxzoom: int = 7) -> None:
    """Een geclusterd PMTiles-bestand met elke tegel tot maxzoom (en ontdubbelde zee)."""
    data = bytearray()
    seen: dict[bytes, tuple[int, int]] = {}
    entries: list[P.Entry] = []
    for tid in range(P.zoom_base(maxzoom + 1)):
        blob = tile_bytes(*P.id_to_zxy(tid))
        if blob in seen:
            off, ln = seen[blob]
        else:
            off, ln = len(data), len(blob)
            data += blob
            seen[blob] = (off, ln)
        last = entries[-1] if entries else None
        if last and last.offset == off and last.tile_id + last.run_length == tid:
            entries[-1] = P.Entry(last.tile_id, off, ln, last.run_length + 1)
        else:
            entries.append(P.Entry(tid, off, ln, 1))
    root, leaves = P.build_directories(entries, P.C_GZIP, room=2000)
    meta = gzip.compress(json.dumps({"name": "nepwereld"}).encode(), mtime=0)
    h = P.Header(
        root_offset=P.HEADER_LEN,
        root_length=len(root),
        metadata_offset=P.HEADER_LEN + len(root),
        metadata_length=len(meta),
        leaf_offset=P.HEADER_LEN + len(root) + len(meta),
        leaf_length=len(leaves),
        data_offset=P.HEADER_LEN + len(root) + len(meta) + len(leaves),
        data_length=len(data),
        addressed_tiles=P.zoom_base(maxzoom + 1),
        tile_entries=len(entries),
        tile_contents=len(seen),
        clustered=True,
        max_zoom=maxzoom,
    )
    path.write_bytes(h.serialize() + root + meta + leaves + bytes(data))


def range_transport(files: dict[str, bytes], calls: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        from urllib.parse import unquote

        calls.append(str(request.url))
        body = files.get(unquote(str(request.url)))
        if body is None:
            return httpx.Response(404)
        rng = request.headers.get("range")
        if not rng:
            return httpx.Response(200, content=body)
        a, b = rng.removeprefix("bytes=").split("-")
        start = int(a)
        end = int(b) if b else len(body) - 1
        return httpx.Response(206, content=body[start : end + 1])

    return httpx.MockTransport(handler)


async def test_uitsnijden_uit_een_bestand_en_serveren(tmp_path):
    world = tmp_path / "wereld.pmtiles"
    make_world(world)
    p = await P.plan(P.FileReader(world), [regios.BE], 7)
    assert p.entries and p.data_bytes > 0
    out = tmp_path / "be.pmtiles"
    size = await P.write_extract(P.FileReader(world), p, out, extra_meta={"x": 1})
    assert out.stat().st_size == size and not (tmp_path / "be.pmtiles.part").exists()
    a = P.Archive(out)
    assert a.header.max_zoom == 7 and a.header.clustered
    assert a.header.min_lon == pytest.approx(regios.BE[0])
    # Binnen België: precies de tegel van de wereld
    for z in range(8):
        x, y = P.lon_to_x(4.4, z), P.lat_to_y(50.8, z)
        assert a.tile(z, x, y) == tile_bytes(z, x, y)
    # Erbuiten: niets
    assert a.tile(7, P.lon_to_x(-70, 7), P.lat_to_y(40, 7)) is None
    meta = await P.metadata(P.FileReader(out), a.header)
    assert meta == {"name": "nepwereld", "x": 1}


async def test_installeren_via_http_en_tegels_via_de_api(client, admin, rt, tmp_path, settings):
    headers, _ = admin
    world = tmp_path / "wereld.pmtiles"
    make_world(world)
    # De build van vandaag: resolve_source zoekt tot 8 dagen terug vanaf nu (geen vaste datum)
    url = f"https://build.example/{datetime.now(UTC):%Y%m%d}.pmtiles"
    sprite = b'{"x": {}}'
    files = {
        url: world.read_bytes(),
        "https://assets.example/sprites/v4/light.json": sprite,
        "https://assets.example/fonts/Noto Sans Regular/0-255.pbf": b"glyphs",
    }
    calls: list[str] = []
    net.TRANSPORT = range_transport(files, calls)
    try:
        await enable(
            client,
            headers,
            tegelbron="https://build.example/{datum}.pmtiles",
            assets="https://assets.example",
            maxzoom=7,
        )
        r = await client.get(f"{API}/regios", headers=headers)
        assert r.status_code == 200, r.text
        be = next(x for x in r.json()["regions"] if x["id"] == "belgie")
        assert be["status"] == "niet" and be["estimate"]["kaart"] > 0
        assert r.json()["routeserver"]["ok"] is False

        r = await client.post(f"{API}/regios/belgie/grootte", headers=headers)
        assert r.status_code == 200, r.text
        assert r.json()["source"] == url and r.json()["kaart"] > 0

        r = await client.post(f"{API}/regios/belgie/installeren", headers=headers)
        assert r.status_code == 202, r.text
        for _ in range(200):
            await asyncio.sleep(0.05)
            r = await client.get(f"{API}/regios", headers=headers)
            be = next(x for x in r.json()["regions"] if x["id"] == "belgie")
            if be["status"] in ("klaar", "fout"):
                break
        assert be["status"] == "klaar", be
        assert be["installed"]["bytes"] > 0

        r = await client.get(f"{API}/info", headers=headers)
        info = r.json()
        assert [x["id"] for x in info["regions"]] == ["belgie"] and info["maxzoom"] == 7
        assert info["bounds"][0] == pytest.approx(regios.BE[0]) and info["routing"] is False
        # Fase 2 (de Android-app): grootte, versie en gebied per regio, en wat offline mee moet
        be = info["regions"][0]
        assert be["bytes"] > 0 and be["installed_at"] and be["bbox"] == list(regios.BE)
        assert info["offline"]["fonts"][0] == "Noto Sans Regular" and 0 in info["offline"]["ranges"]

        # De kaartstijl voor MapLibre Native: paden op dit platform, lagen van Protomaps
        r = await client.get(f"{API}/stijl/dark.json", headers=headers)
        st = r.json()
        assert r.status_code == 200 and st["version"] == 8 and len(st["layers"]) > 50
        assert st["sprite"] == "/api/v1/navigatie/sprites/dark"
        assert st["sources"]["protomaps"]["maxzoom"] == 7
        assert {ly.get("source") for ly in st["layers"]} - {None} == {"protomaps"}
        assert (await client.get(f"{API}/stijl/paars.json", headers=headers)).status_code == 422

        z, x, y = 6, P.lon_to_x(4.4, 6), P.lat_to_y(50.8, 6)
        r = await client.get(f"{API}/tegels/{z}/{x}/{y}.mvt", headers=headers)
        assert r.status_code == 200 and r.content == f"{z}/{x}/{y}".encode()
        assert r.headers["content-type"] == "application/vnd.mapbox-vector-tile"
        r = await client.get(f"{API}/tegels/6/0/0.mvt", headers=headers)
        assert r.status_code == 204
        r = await client.get(f"{API}/tegels/{z}/{x}/{y}.mvt")
        assert r.status_code == 401

        # Lettertypes en iconen: bij de installatie lokaal gezet, daarna zonder netwerk
        net.TRANSPORT = range_transport({}, calls)
        r = await client.get(f"{API}/sprites/light.json", headers=headers)
        assert r.status_code == 200 and r.content == sprite
        r = await client.get(f"{API}/fonts/Noto Sans Regular/0-255.pbf", headers=headers)
        assert r.status_code == 200 and r.content == b"glyphs"
        r = await client.get(f"{API}/fonts/Noto Sans Regular/1-256.pbf", headers=headers)
        assert r.status_code == 404
        r = await client.get(f"{API}/fonts/..%2Fetc/0-255.pbf", headers=headers)
        assert r.status_code == 404

        # Het bestand zelf (fase 2: offline in de app), met Range
        r = await client.get(
            f"{API}/regios/belgie/bestand", headers={**headers, "Range": "bytes=0-6"}
        )
        assert r.status_code == 206 and r.content == b"PMTiles"
        # De versie (zoals /info) en de ETag: verder downloaden alleen op dezelfde kaart
        assert r.headers["x-kaart-versie"] == be["installed_at"]
        etag = r.headers["etag"]
        r = await client.get(
            f"{API}/regios/belgie/bestand",
            headers={**headers, "Range": "bytes=7-", "If-Range": etag},
        )
        assert r.status_code == 206 and len(r.content) == be["bytes"] - 7
        r = await client.get(
            f"{API}/regios/belgie/bestand",
            headers={**headers, "Range": "bytes=7-", "If-Range": '"een-andere-kaart"'},
        )
        assert r.status_code == 200 and len(r.content) == be["bytes"]

        # Routedata voor de routeserver, zonder login
        r = await client.get(f"{API}/routedata")
        assert r.text == "https://download.geofabrik.de/europe/belgium-latest.osm.pbf\n"

        r = await client.delete(f"{API}/regios/belgie", headers=headers)
        assert r.status_code == 204
        r = await client.get(f"{API}/info", headers=headers)
        assert r.json()["regions"] == [] and r.json()["bounds"] is None
    finally:
        net.TRANSPORT = None


async def test_geen_recente_wereldkaart():
    calls: list[str] = []
    async with httpx.AsyncClient(transport=range_transport({}, calls)) as c:
        with pytest.raises(P.PMTilesFout):
            await dienst.resolve_source(c, "https://x.example/{datum}.pmtiles")
    assert len(calls) == 9


# --- verkeer (DATEX II) ---

DATEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<d2:payload xmlns:d2="http://datex2.eu/schema/3/d2Payload"
  xmlns:sit="http://datex2.eu/schema/3/situation" xmlns:com="http://datex2.eu/schema/3/common"
  xmlns:loc="http://datex2.eu/schema/3/locationReferencing"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xsi:type="sit:SituationPublication">
 <sit:situation id="S1">
  <sit:overallSeverity>high</sit:overallSeverity>
  <sit:situationRecord id="R1" version="3" xsi:type="sit:Accident">
   <sit:validity><com:validityStatus>active</com:validityStatus>
    <com:validityTimeSpecification><com:overallStartTime>2026-12-08T14:00:00+01:00</com:overallStartTime></com:validityTimeSpecification>
   </sit:validity>
   <sit:generalPublicComment><sit:comment><com:values>
     <com:value lang="fr">Accident</com:value>
     <com:value lang="nl">Ongeval op E40 richting Brussel</com:value>
   </com:values></sit:comment></sit:generalPublicComment>
   <sit:impact><sit:delays><sit:delayTimeValue>600</sit:delayTimeValue></sit:delays></sit:impact>
   <sit:locationReference xsi:type="loc:PointLocation">
   <loc:pointByCoordinates><loc:pointCoordinates>
     <loc:latitude>50.90</loc:latitude><loc:longitude>4.10</loc:longitude>
   </loc:pointCoordinates></loc:pointByCoordinates>
   <loc:roadInformation><loc:roadNumber>E40</loc:roadNumber></loc:roadInformation>
   </sit:locationReference>
   <sit:accidentType>collision</sit:accidentType>
  </sit:situationRecord>
 </sit:situation>
 <sit:situation id="S2">
  <sit:situationRecord id="R2" version="1" xsi:type="sit:RoadOrCarriagewayOrLaneManagement">
   <sit:roadOrCarriagewayOrLaneManagementType>roadClosed</sit:roadOrCarriagewayOrLaneManagementType>
   <sit:locationReference><loc:gmlLineString>
    <loc:posList>50.95 4.50 50.96 4.52</loc:posList>
   </loc:gmlLineString></sit:locationReference>
  </sit:situationRecord>
  <sit:situationRecord id="R3" xsi:type="sit:MaintenanceWorks">
   <sit:validity><com:validityStatus>suspended</com:validityStatus></sit:validity>
   <loc:latitude>51.0</loc:latitude><loc:longitude>4.0</loc:longitude>
  </sit:situationRecord>
  <sit:situationRecord id="R4" xsi:type="sit:MaintenanceWorks"/>
 </sit:situation>
</d2:payload>"""


def test_datex_ii_meldingen():
    items = verkeer.parse_datex([DATEX[:500], DATEX[500:]])
    assert [m.id for m in items] == ["vvc:R1:3", "vvc:R2:1"]
    a, b = items
    assert (a.soort, a.titel, a.weg, a.vertraging_s) == ("ongeval", "Ongeval", "E40", 600)
    assert a.tekst == "Ongeval op E40 richting Brussel" and a.punten == [[4.1, 50.9]]
    assert a.ernst == "high" and a.begin == "2026-12-08T14:00:00+01:00"
    assert b.dicht and b.titel == "Weg afgesloten" and b.punten == [[4.5, 50.95], [4.52, 50.96]]


def test_foutmeldingen_zonder_sleutels():
    tomtom = "Client error '403' for url 'https://api.tomtom.com/x.json?key=GEHEIM&bbox=1'"
    assert "GEHEIM" not in verkeer.safe_error(tomtom)
    assert verkeer.safe_error(tomtom).endswith("x.json?…'")
    assert "geheim" not in verkeer.safe_error("bron: token=geheim apikey=geheim")
    assert verkeer.safe_error("Vlaams Verkeerscentrum: HTTP 503") == (
        "Vlaams Verkeerscentrum: HTTP 503"
    )


async def test_zoeken_zonder_precieze_plek_en_nette_fouten():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/reverse") or req.url.params.get("q") == "kapot":
            # Overbelast of geblokkeerd: een HTML-pagina met 200
            return httpx.Response(200, text="<html>druk</html>")
        row = {"lat": "51.2", "lon": "4.4", "name": "Kerk", "display_name": "Kerk, Antwerpen"}
        return httpx.Response(200, json=[row])

    net.TRANSPORT = httpx.MockTransport(handler)
    route._search.clear()
    try:
        route._last_call = 0.0
        out = await route.search("https://nominatim.example", "kerk", (4.40321, 51.21987))
        assert out == [{"name": "Kerk", "label": "Kerk, Antwerpen", "lat": 51.2, "lon": 4.4}]
        # Een vak van ±1° rond de plek op 0,1° afgerond: niet je precieze plek naar buiten
        assert seen[-1].url.params["viewbox"] == "3.4,52.2,5.4,50.2"
        route._last_call = 0.0
        await route.search("https://nominatim.example", "pool", (179.95, 89.99))
        assert seen[-1].url.params["viewbox"] == "178.9,90.0,180.0,89.0"
        route._last_call = 0.0
        with pytest.raises(route.RouteFout) as err:
            await route.search("https://nominatim.example", "kapot", None)
        assert err.value.code == "navigatie_zoeken"
        route._last_call = 0.0
        assert await route.reverse("https://nominatim.example", 51.2, 4.4) is None
    finally:
        net.TRANSPORT = None
        route._search.clear()


def test_meldingen_langs_de_route():
    items = [m.public() for m in verkeer.parse_datex(DATEX)]
    line = [[4.0, 50.9], [4.2, 50.9], [4.5, 50.95]]
    found = verkeer.along(items, line)
    assert [m["id"] for m in found] == ["vvc:R1:3", "vvc:R2:1"]
    assert 0 < found[0]["op_route_m"] < found[1]["op_route_m"]
    assert verkeer.along(items, [[3.0, 50.0], [3.1, 50.0]]) == []
    assert verkeer.in_bbox(items, (4.4, 50.9, 4.6, 51.0))[0]["id"] == "vvc:R2:1"


# --- routes ---


def encode_polyline(points: list[list[float]], precision: int = 6) -> str:
    out = []
    plat = plon = 0
    f = 10**precision
    for lon, lat in points:
        for v, prev in ((round(lat * f), plat), (round(lon * f), plon)):
            d = v - prev
            d = ~(d << 1) if d < 0 else d << 1
            while d >= 0x20:
                out.append(chr((0x20 | (d & 0x1F)) + 63))
                d >>= 5
            out.append(chr(d + 63))
        plat, plon = round(lat * f), round(lon * f)
    return "".join(out)


def test_polyline():
    pts = [[4.0, 50.9], [4.123456, 50.912345], [-3.5, -12.25]]
    assert route.decode_polyline(encode_polyline(pts)) == pts


def valhalla_transport(seen: list[dict]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/status":
            return httpx.Response(200, json={"version": "3.9.3"})
        if request.url.host == "www.verkeerscentrum.be":
            return httpx.Response(200, content=DATEX)
        body = json.loads(request.content)
        seen.append(body)
        if body["locations"][0]["lat"] == 0:
            return httpx.Response(400, json={"error_code": 442, "error": "No path could be found"})
        shape = encode_polyline([[4.0, 50.9], [4.2, 50.9], [4.5, 50.95]])
        trip = {
            "summary": {"length": 42.5, "time": 1800},
            "legs": [
                {
                    "shape": shape,
                    "maneuvers": [
                        {
                            "instruction": "Rij naar het oosten.",
                            "length": 10,
                            "time": 600,
                            "type": 1,
                            "begin_shape_index": 0,
                            "street_names": ["E40"],
                        },
                        {
                            "instruction": "U bent aangekomen.",
                            "length": 0,
                            "time": 0,
                            "type": 4,
                            "begin_shape_index": 2,
                        },
                    ],
                }
            ],
        }
        return httpx.Response(200, json={"trip": trip, "alternates": [{"trip": trip}]})

    return httpx.MockTransport(handler)


async def test_route_met_verkeer_en_afsluitingen(client, admin, rt):
    headers, _ = admin
    seen: list[dict] = []
    net.TRANSPORT = valhalla_transport(seen)
    verkeer.forget()
    try:
        await enable(client, headers, routeserver="http://valhalla.lan:8002")
        body = {"punten": [{"lat": 50.9, "lon": 4.0}, {"lat": 50.95, "lon": 4.5}]}
        r = await client.post(f"{API}/route", json=body, headers=headers)
        assert r.status_code == 200, r.text
        out = r.json()
        assert len(out["routes"]) == 2 and out["vermeden"] == 1
        t = out["routes"][0]
        assert t["km"] == 42.5 and t["s"] == 1800 and t["lijn"][0] == [4.0, 50.9]
        assert t["stappen"][0]["tekst"] == "Rij naar het oosten." and t["stappen"][1]["i"] == 2
        assert [m["id"] for m in t["verkeer"]] == ["vvc:R1:3", "vvc:R2:1"]
        assert t["vertraging_s"] == 600
        req = seen[-1]
        assert req["costing"] == "auto" and req["directions_options"]["language"] == "nl-NL"
        assert req["exclude_locations"] == [{"lon": 4.52, "lat": 50.96}]

        # Fiets: geen afsluitingen vermijden, geen verkeer
        r = await client.post(f"{API}/route", json={**body, "profiel": "fiets"}, headers=headers)
        assert r.status_code == 200 and seen[-1]["costing"] == "bicycle"
        assert "exclude_locations" not in seen[-1] and r.json()["routes"][0]["verkeer"] == []

        # Geen route
        bad = {"punten": [{"lat": 0, "lon": 0}, {"lat": 1, "lon": 1}]}
        r = await client.post(f"{API}/route", json=bad, headers=headers)
        assert r.status_code == 422 and r.json()["detail"]["code"] == "navigatie_geen_route"

        r = await client.get(f"{API}/verkeer", params={"bbox": "4.4,50.9,4.6,51"}, headers=headers)
        assert [m["id"] for m in r.json()["items"]] == ["vvc:R2:1"]
        assert r.json()["attribution"] == [verkeer.VerkeerscentrumVlaanderen.vermelding]

        r = await client.get(f"{API}/gezondheid")
        assert r.json()["routeserver"]["ok"] and r.json()["status"] == "leeg"
        # Zonder login geen foutteksten (adressen, sleutels)
        assert set(r.json()["routeserver"]) == {"ok", "version"}
    finally:
        net.TRANSPORT = None
        verkeer.forget()


async def test_uit_geen_routes(client, admin):
    headers, _ = admin
    r = await client.get(f"{API}/info", headers=headers)
    assert r.status_code == 404


async def test_plek_in_de_browser_alleen_met_de_plugin(client, admin, rt):
    """Permissions-Policy: met de plugin aan mag de eigen pagina de plek vragen ("Mijn locatie",
    rijden in de browser); uit blijft geolocation=() (review 13-12: de knop faalde altijd)."""
    headers, _ = admin
    r = await client.get("/health")
    assert r.headers["permissions-policy"].endswith("geolocation=()")
    await enable(client, headers)
    r = await client.get("/health")
    assert r.headers["permissions-policy"] == (
        "camera=(self), microphone=(self), display-capture=(self), geolocation=(self)"
    )


# --- hulp ---


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins


async def enable(http, headers, **values) -> None:
    r = await http.put(
        "/api/v1/admin/plugins/navigatie/options", json={"values": values}, headers=headers
    )
    assert r.status_code == 200, r.text
    r = await http.post("/api/v1/admin/plugins/navigatie/enable", headers=headers)
    assert r.status_code == 200, r.text
    # De runtime koppelt de routes binnen zijn ronde
    for _ in range(100):
        r = await http.get(f"{API}/gezondheid")
        if r.status_code == 200:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("routes van navigatie niet gekoppeld")
