"""The release notes of one version from CHANGELOG.md (Keep a Changelog), for the GitHub release.

    python3 -I tools/release/notes.py v1.2.3 [CHANGELOG.md]

Prints the section `## [1.2.3]` up to the next `## [`. Exit 1 if the version is missing, so a
tag without a changelog entry does not get an empty release.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


def section(text: str, version: str) -> str | None:
    version = version.removeprefix("v")
    head = re.compile(r"^## \[(?P<v>[^\]]+)\]", re.M)
    found = [(m.start(), m.end(), m.group("v")) for m in head.finditer(text)]
    for i, (_start, end, v) in enumerate(found):
        if v == version:
            stop = found[i + 1][0] if i + 1 < len(found) else len(text)
            return text[end:stop].split("\n", 1)[-1].strip()
    return None


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    path = Path(argv[2] if len(argv) > 2 else "CHANGELOG.md")
    notes = section(path.read_text(encoding="utf-8"), argv[1])
    if not notes:
        print(f"No section for {argv[1]} in {path}", file=sys.stderr)
        return 1
    print(notes)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
