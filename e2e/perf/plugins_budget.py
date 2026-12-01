"""Perf-budget van de plugins (docs/plugins.md, richtlijn 7): alles uit tegenover alles aan.

Per stand (PLATFORM_PLUGINS_FORCE=uit en =aan) start het script de server RUNS keer koud
(python -m app.serve, productie-build uit web/dist) en meet:
- start: van het starten van het proces tot /health 200 antwoordt;
- rss: het geheugen van het proces (VmRSS) net daarna;
- eerste pagina: GET / plus de scripts en stijlen die index.html meteen laadt (HTTP, geen
  browser; de browsermeting van de eerste weergave is first_view.py);
- api: de mediaan van 20 keer GET /health (de kern zelf).

Poorten (de mediaan per stand):
- aan mag hoogstens START_EXTRA langzamer starten dan uit, plus START_FACTOR;
- aan mag hoogstens RSS_EXTRA meer geheugen gebruiken dan uit;
- de eerste pagina is met alles aan niet groter dan met alles uit (plugins zijn lazy chunks).
De grootte van de eerste lading zelf bewaakt `npm run budget` (ook: geen plugin-code erin).

Met E2E_PERF_REPORT_ONLY=1 faalt het nooit (de runners van CI zijn te wisselend voor tijden);
de vaste poort zonder tijden is api/tests/test_plugins_kosten.py. Met E2E_PERF_OUT schrijft het
plugins_budget.json.

    cd api && uv run python ../e2e/perf/plugins_budget.py --runs 3
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from conftest import Server, median, report_only, write_result  # noqa: E402

START_FACTOR = 1.25
START_EXTRA_S = 1.0
RSS_EXTRA_MB = 150
ASSET = re.compile(r'(?:src|href)="(/assets/[^"]+\.(?:js|css))"')


def _rss_mb(pid: int) -> float | None:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    except OSError:
        return None
    return None


def _first_page(url: str) -> tuple[float, int]:
    """Tijd en bytes voor index.html en wat het meteen laadt."""
    with httpx.Client(base_url=url, trust_env=False, timeout=30) as http:
        t0 = time.perf_counter()
        index = http.get("/")
        total = len(index.content)
        for asset in sorted(set(ASSET.findall(index.text))):
            total += len(http.get(asset).content)
        return time.perf_counter() - t0, total


def measure(mode: str, runs: int) -> dict:
    starts, rss, pages, sizes, api = [], [], [], [], []
    for i in range(runs):
        with tempfile.TemporaryDirectory(prefix=f"plugins-{mode}-") as tmp:
            server = Server(Path(tmp) / "data", env={"PLATFORM_PLUGINS_FORCE": mode})
            t0 = time.perf_counter()
            server.start()
            starts.append(time.perf_counter() - t0)
            try:
                assert server.proc is not None
                rss.append(_rss_mb(server.proc.pid) or 0.0)
                seconds, size = _first_page(server.url)
                pages.append(seconds)
                sizes.append(size)
                timings = []
                for _ in range(20):
                    t1 = time.perf_counter()
                    server.request("GET", "/health", expect=200)
                    timings.append(time.perf_counter() - t1)
                api.append(median(timings))
            finally:
                server.stop()
        print(
            f"{mode} run {i + 1}: start {starts[-1]:.2f} s, rss {rss[-1]:.0f} MB", file=sys.stderr
        )
    return {
        "start_s": median(starts),
        "rss_mb": median(rss),
        "first_page_s": median(pages),
        "first_page_bytes": max(sizes),
        "health_ms": (median(api) or 0) * 1000,
        "runs": runs,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    uit = measure("uit", args.runs)
    aan = measure("aan", args.runs)
    problems = []
    if aan["start_s"] > uit["start_s"] * START_FACTOR + START_EXTRA_S:
        problems.append(f"start met alles aan {aan['start_s']:.2f} s, uit {uit['start_s']:.2f} s")
    if aan["rss_mb"] > uit["rss_mb"] + RSS_EXTRA_MB:
        problems.append(
            f"geheugen met alles aan {aan['rss_mb']:.0f} MB, uit {uit['rss_mb']:.0f} MB"
        )
    if aan["first_page_bytes"] > uit["first_page_bytes"]:
        problems.append(
            f"eerste pagina met alles aan {aan['first_page_bytes']} B"
            f" > uit {uit['first_page_bytes']} B"
        )
    result = {"uit": uit, "aan": aan, "problems": problems, "ok": not problems}
    write_result("plugins_budget", result)
    print(json.dumps(result, indent=2))
    if problems and not report_only():
        for p in problems:
            print(f"FOUT {p}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
