"""De gebouwde client-apps in een GitHub-release zetten, maar nooit een oudere versie over een
nieuwere (client-apps 14/12).

    python3 -I tools/release/clients_publish.py --tag clients --version 0.8.0+69 out/a.apk [...]

Het label van elke asset is de versie (`0.8.0`, Android met de versionCode erachter:
`0.8.0+69`); het platform toont die op /apps en de apps vergelijken ermee. Staat er in de release
al een nieuwere versie van een bestand, dan slaat dit script dat bestand over (met een
waarschuwing in de log van GitHub Actions) in plaats van het te vervangen. Zo kan een herbouw van
een oudere commit (of een vergissing in de workflow) de apps van iedereen niet terugzetten.

Welke builds publiceren (alleen main, de integratiebranch en tags clients-v*) beslist de workflow;
dit script bewaakt alleen de volgorde. Het gebruikt `gh` en GITHUB_REPOSITORY.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def key(version: str) -> tuple[tuple[int, int, int], int | None]:
    """("0.8.0+69") → ((0, 8, 0), 69). Wat geen getal is, telt als 0; zonder +code: None."""
    version = version.strip().removeprefix("v")
    main, _, build = version.partition("+")
    parts = [int(p) if p.isdigit() else 0 for p in re.split(r"[.-]", main)[:3]]
    parts += [0] * (3 - len(parts))
    code = int(build) if build.isdigit() else None
    return (parts[0], parts[1], parts[2]), code


def older(new: str, old: str) -> bool:
    """Is `new` ouder dan `old`? Met een code aan beide kanten telt de code (Android weigert zelf
    een lagere versionCode), anders de versie."""
    (nv, nc), (ov, oc) = key(new), key(old)
    if nc is not None and oc is not None:
        return nc < oc
    return nv < ov


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def labels(repo: str, tag: str) -> dict[str, str] | None:
    """{bestandsnaam: label} van de release, of None als ze er nog niet is."""
    try:
        data = json.loads(gh("api", f"repos/{repo}/releases/tags/{tag}"))
    except subprocess.CalledProcessError:
        return None
    return {a["name"]: a.get("label") or "" for a in data.get("assets", [])}


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--tag", required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--title", default="Client-apps")
    p.add_argument("--notes", default="De gebouwde apps; het platform haalt ze zelf op voor /apps.")
    p.add_argument("files", nargs="+")
    args = p.parse_args(argv)
    repo = os.environ["GITHUB_REPOSITORY"]
    sha = os.environ.get("GITHUB_SHA", "")
    have = labels(repo, args.tag)
    if have is None:
        create = [
            "release",
            "create",
            args.tag,
            "--prerelease",
            "--title",
            args.title,
            "--notes",
            args.notes,
        ]
        if sha:
            create += ["--target", sha]
        try:
            gh(*create)
        except subprocess.CalledProcessError:
            pass  # tegelijk gemaakt door een andere job
        have = {}
    for f in args.files:
        name = Path(f).name
        old = have.get(name)
        if old and older(args.version, old):
            print(f"::warning::{name} {args.version} niet gepubliceerd: {args.tag} heeft {old}")
            continue
        gh("release", "upload", args.tag, f"{f}#{args.version}", "--clobber")
        # ASCII: de Windows-runner schrijft cp1252 en struikelde over de pijl
        print(f"{name} {args.version} -> {args.tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
