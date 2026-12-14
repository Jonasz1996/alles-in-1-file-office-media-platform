#!/usr/bin/env python3
"""Belastingstest (stappenplan fase 2, open punt): parallelle uploads en mappen lijsten.

Alleen de standaardbibliotheek, zoals zoek_100k.py: draait met elke python3, ook vanaf een
laptop tegen de echte installatie. Twee delen, na elkaar:

1. uploads: --uploads clients tegelijk (standaard 50), elk één bestand van --grootte MiB met
   eigen willekeurige inhoud (geen dedupe), via PUT /api/v1/files/{map}/upload;
2. lijsten: --lijst-rps verzoeken per seconde (standaard 200) op GET /files/{map}/children,
   verdeeld over --lijst-clients verbindingen, --duur seconden lang.

Alles in een nieuwe map "belasting-<tijd>" in de hoofdmap; met --opruimen (standaard aan) gaat
die map daarna naar de prullenbak en wordt hij definitief gewist.

Inloggen: --setup maakt op een lege installatie de eerste beheerder (de testharnas,
api/tests/perf/test_belasting.py); anders --email en --wachtwoord. Staat 2FA aan voor dat
account, geef dan --token (een access token uit de browser: DevTools, verzoek naar /api/v1,
kop Authorization zonder "Bearer "). Een token is 15 minuten geldig, ruim genoeg voor een run.

Zet de snelheidsgrenzen (PLATFORM_RATE_LIMITS) niet uit op een echte installatie: dan meet je
de 429's. Draai tegen een test-LXC, of tel 429 apart (de uitvoer doet dat).

Uitvoer: een blok === kort === en met --json alles als JSON. Met --poort-upload-p95 en
--poort-lijst-p95 (ms) en --min-rps faalt het script (exit 1) als een poort niet gehaald wordt;
zonder is het alleen een rapport.

    python3 e2e/perf/belasting.py --url https://media.voorbeeld.be --email ik@voorbeeld.be \\
        --wachtwoord '…' --uploads 50 --grootte 5 --lijst-rps 200 --duur 30
"""

from __future__ import annotations

import argparse
import http.client
import json
import math
import os
import ssl
import statistics
import sys
import threading
import time
import urllib.parse


def pct(values: list[float], q: float) -> float:
    """Het q-percentiel (nearest rank); 0 bij geen waarden."""
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, max(0, math.ceil(q * len(s) / 100) - 1))]


class Klant:
    """Eén HTTP(S)-verbinding (keep-alive) met het token in de kop."""

    def __init__(self, url: str, token: str = "", onveilig: bool = False) -> None:
        p = urllib.parse.urlsplit(url)
        self.https = p.scheme == "https"
        self.host = p.hostname or "127.0.0.1"
        self.port = p.port or (443 if self.https else 80)
        self.ctx = ssl._create_unverified_context() if onveilig else ssl.create_default_context()
        self.token = token
        self.conn = self._nieuw()

    def _nieuw(self) -> http.client.HTTPConnection:
        if self.https:
            return http.client.HTTPSConnection(self.host, self.port, timeout=300, context=self.ctx)
        return http.client.HTTPConnection(self.host, self.port, timeout=300)

    def vraag(self, methode: str, pad: str, body: bytes | None = None, kop: dict | None = None):
        kop = dict(kop or {})
        if self.token:
            kop["Authorization"] = f"Bearer {self.token}"
        for poging in range(2):
            try:
                begin = time.perf_counter()
                self.conn.request(methode, pad, body=body, headers=kop)
                r = self.conn.getresponse()
                inhoud = r.read()
                return r.status, inhoud, (time.perf_counter() - begin) * 1000
            except (ConnectionError, http.client.HTTPException, TimeoutError):
                self.conn.close()
                self.conn = self._nieuw()
                if poging:
                    raise
        raise RuntimeError("onbereikbaar")

    def json(self, methode: str, pad: str, body: dict | None = None):
        data = json.dumps(body).encode() if body is not None else None
        kop = {"Content-Type": "application/json"} if data is not None else {}
        status, inhoud, ms = self.vraag(methode, pad, data, kop)
        try:
            return status, (json.loads(inhoud) if inhoud else None), ms
        except ValueError:
            return status, None, ms


def aanmelden(args) -> str:
    if args.token:
        return args.token
    k = Klant(args.url, onveilig=args.onveilig)
    if args.setup:
        body = {"email": args.email, "display_name": "Belasting", "password": args.wachtwoord}
        # De setup-code van de console (python -m app.cli setup-code), als de server er een vraagt
        if os.environ.get("SETUP_CODE"):
            body["setup_code"] = os.environ["SETUP_CODE"]
        status, data, _ = k.json("POST", "/api/v1/auth/setup", body)
        if status != 201:
            raise SystemExit(f"setup lukte niet ({status}): {data}")
        return data["access_token"]
    status, data, _ = k.json(
        "POST", "/api/v1/auth/login", {"email": args.email, "password": args.wachtwoord}
    )
    if status != 200 or not (data or {}).get("access_token"):
        raise SystemExit(f"inloggen gaf geen token ({status}); staat 2FA aan, geef dan --token mee")
    return data["access_token"]


def _fouten(statussen: list[int]) -> dict[str, int]:
    uit: dict[str, int] = {}
    for s in statussen:
        uit[str(s)] = uit.get(str(s), 0) + 1
    return uit


def uploads(args, token: str, map_id: str) -> dict:
    n, grootte = args.uploads, int(args.grootte * 1024 * 1024)
    ms: list[float] = [0.0] * n
    status: list[int] = [0] * n
    start = threading.Barrier(n + 1)

    def een(i: int) -> None:
        k = Klant(args.url, token, args.onveilig)
        data = os.urandom(grootte)  # eigen inhoud: de server mag niet dedupliceren
        pad = f"/api/v1/files/{map_id}/upload?" + urllib.parse.urlencode(
            {"name": f"upload-{i:03d}.bin", "conflict": "rename"}
        )
        start.wait()
        try:
            status[i], _, ms[i] = k.vraag(
                "PUT", pad, data, {"Content-Type": "application/octet-stream"}
            )
        except Exception:  # noqa: BLE001 - telt als fout, het rapport noemt het
            status[i] = 0

    draden = [threading.Thread(target=een, args=(i,), daemon=True) for i in range(n)]
    for d in draden:
        d.start()
    start.wait()
    begin = time.perf_counter()
    for d in draden:
        d.join()
    seconden = time.perf_counter() - begin
    goed = [m for m, s in zip(ms, status, strict=True) if s == 201]
    return {
        "n": n,
        "mib": args.grootte,
        "goed": len(goed),
        "seconden": seconden,
        "mib_per_s": len(goed) * args.grootte / seconden if seconden else 0.0,
        "p50": statistics.median(goed) if goed else 0.0,
        "p95": pct(goed, 95),
        "max": max(goed, default=0.0),
        "fout": _fouten([s for s in status if s != 201]),
    }


def lijsten(args, token: str, map_id: str) -> dict:
    clients, rps, duur = args.lijst_clients, args.lijst_rps, args.duur
    interval = clients / rps  # elke client zijn eigen deel van het ritme
    ms: list[list[float]] = [[] for _ in range(clients)]
    status: list[list[int]] = [[] for _ in range(clients)]
    achter: list[int] = [0] * clients  # zoveel keer liep een client achter op het ritme
    start = threading.Barrier(clients + 1)
    pad = f"/api/v1/files/{map_id}/children?limit=100"

    def een(i: int) -> None:
        k = Klant(args.url, token, args.onveilig)
        start.wait()
        t0 = time.perf_counter() + i * interval / clients  # verspreid, niet allemaal tegelijk
        stap = 0
        while True:
            doel = t0 + stap * interval
            nu = time.perf_counter()
            # Op de klok stoppen: loopt de server achter, dan niet de gemiste stappen inhalen
            if doel - t0 >= duur or nu - t0 >= duur:
                return
            if doel > nu:
                time.sleep(doel - nu)
            elif nu - doel > interval:
                achter[i] += 1
            try:
                s, _, m = k.vraag("GET", pad)
            except Exception:  # noqa: BLE001
                s, m = 0, 0.0
            status[i].append(s)
            if s == 200:
                ms[i].append(m)
            stap += 1

    draden = [threading.Thread(target=een, args=(i,), daemon=True) for i in range(clients)]
    for d in draden:
        d.start()
    start.wait()
    begin = time.perf_counter()
    for d in draden:
        d.join()
    seconden = time.perf_counter() - begin
    alle = [m for r in ms for m in r]
    statussen = [s for r in status for s in r]
    return {
        "doel_rps": rps,
        "clients": clients,
        "seconden": seconden,
        "verzoeken": len(statussen),
        "rps": len(statussen) / seconden if seconden else 0.0,
        "p50": statistics.median(alle) if alle else 0.0,
        "p95": pct(alle, 95),
        "p99": pct(alle, 99),
        "max": max(alle, default=0.0),
        "achter": sum(achter),
        "fout": _fouten([s for s in statussen if s != 200]),
    }


def opruimen(args, token: str, map_id: str) -> None:
    k = Klant(args.url, token, args.onveilig)
    status, _, _ = k.vraag("DELETE", f"/api/v1/files/{map_id}")
    if status == 204:
        k.vraag("DELETE", f"/api/v1/trash/{map_id}")


def kort(uit: dict) -> str:
    u, li = uit["uploads"], uit["lijsten"]
    return "\n".join([
        "=== kort ===",
        f"uploads: {u['goed']}/{u['n']} van {u['mib']:g} MiB in {u['seconden']:.1f} s "
        f"({u['mib_per_s']:.1f} MiB/s); p50 {u['p50']:.0f} ms, p95 {u['p95']:.0f}, "
        f"max {u['max']:.0f}; fouten {u['fout'] or 'geen'}",
        f"lijsten: {li['verzoeken']} in {li['seconden']:.1f} s = {li['rps']:.0f}/s "
        f"(doel {li['doel_rps']}, {li['clients']} clients, {li['achter']} keer achter); "
        f"p50 {li['p50']:.1f} ms, p95 {li['p95']:.1f}, p99 {li['p99']:.1f}, max {li['max']:.1f}; "
        f"fouten {li['fout'] or 'geen'}",
    ])  # fmt: skip


def poorten(args, uit: dict) -> list[str]:
    u, li = uit["uploads"], uit["lijsten"]
    fout = []
    if u["fout"]:
        fout.append(f"uploads met fouten: {u['fout']}")
    if li["fout"]:
        fout.append(f"lijsten met fouten: {li['fout']}")
    if args.poort_upload_p95 and u["p95"] > args.poort_upload_p95:
        fout.append(f"upload p95 {u['p95']:.0f} > {args.poort_upload_p95:g} ms")
    if args.poort_lijst_p95 and li["p95"] > args.poort_lijst_p95:
        fout.append(f"lijst p95 {li['p95']:.1f} > {args.poort_lijst_p95:g} ms")
    if args.min_rps and li["rps"] < args.min_rps:
        fout.append(f"lijsten {li['rps']:.0f}/s < {args.min_rps:g}/s")
    return fout


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--url", required=True)
    p.add_argument("--email", default="")
    p.add_argument("--wachtwoord", default="")
    p.add_argument("--token", default="")
    p.add_argument("--setup", action="store_true", help="eerste beheerder maken (lege installatie)")
    p.add_argument("--onveilig", action="store_true", help="TLS-certificaat niet controleren")
    p.add_argument("--uploads", type=int, default=50)
    p.add_argument("--grootte", type=float, default=5.0, help="MiB per upload")
    p.add_argument("--lijst-rps", type=int, default=200)
    p.add_argument("--lijst-clients", type=int, default=20)
    p.add_argument("--duur", type=float, default=30.0, help="seconden lijsten")
    p.add_argument("--poort-upload-p95", type=float, default=0.0)
    p.add_argument("--poort-lijst-p95", type=float, default=0.0)
    p.add_argument("--min-rps", type=float, default=0.0)
    p.add_argument("--json", default="")
    p.add_argument("--niet-opruimen", action="store_true")
    args = p.parse_args(argv)
    if not args.token and not (args.email and args.wachtwoord):
        p.error("geef --token, of --email en --wachtwoord")

    token = aanmelden(args)
    k = Klant(args.url, token, args.onveilig)
    status, root, _ = k.json("GET", "/api/v1/files/root")
    if status != 200:
        raise SystemExit(f"hoofdmap niet te lezen ({status})")
    naam = time.strftime("belasting-%Y%m%d-%H%M%S")
    status, map_, _ = k.json(
        "POST", f"/api/v1/files/{root['folder']['id']}/folders", {"name": naam}
    )
    if status != 201:
        raise SystemExit(f"map maken lukte niet ({status}): {map_}")
    try:
        uit = {"map": naam, "uploads": uploads(args, token, map_["id"])}
        uit["lijsten"] = lijsten(args, token, map_["id"])
    finally:
        if not args.niet_opruimen:
            opruimen(args, token, map_["id"])
    fout = poorten(args, uit)
    uit["poorten"] = fout
    print(kort(uit))
    for regel in fout:
        print(f"POORT: {regel}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(uit, f, indent=1)
    return 1 if fout else 0


if __name__ == "__main__":
    sys.exit(main())
