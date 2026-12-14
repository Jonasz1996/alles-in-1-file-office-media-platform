"""Negeerpatronen zoals .stignore van Syncthing (plugin `sync`, docs/synchroniseren.md).

- Eén patroon per regel; `//` is commentaar; `#include` wordt overgeslagen.
- `*` = alles behalve `/`, `**` = alles ook `/`, `?` = één teken, `[a-z]`, `{a,b}`, `\\` escape.
- Zonder `/` vooraan geldt het patroon in elke map; met `/` vooraan alleen vanaf de hoofdmap.
- Een patroon dat een map raakt, raakt alles daarin.
- `!` vooraan: juist niet negeren. `(?i)`: hoofdletters maken niet uit. `(?d)`: mag weg als het
  het verwijderen van een map in de weg staat.
- Het eerste patroon dat past, beslist.

Altijd genegeerd (zoals Syncthing): .stfolder, .stignore, .stversions en tijdelijke bestanden.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

ALWAYS = re.compile(
    r"(^|/)(\.stfolder|\.stignore|\.stversions|\.stfolder\.removed-[^/]*|~syncthing~[^/]*\.tmp"
    r"|\.syncthing\.[^/]*\.tmp)(/|$)"
)


def _glob(p: str) -> str:
    out, i, n = [], 0, len(p)
    while i < n:
        c = p[i]
        if c == "\\" and i + 1 < n:
            out.append(re.escape(p[i + 1]))
            i += 2
            continue
        if c == "*":
            if p[i : i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            j = p.find("]", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                body = p[i + 1 : j]
                if body.startswith("!"):
                    body = "^" + body[1:]
                out.append("[" + body.replace("\\", "\\\\") + "]")
                i = j + 1
                continue
        elif c == "{":
            j = p.find("}", i + 1)
            if j == -1:
                out.append(re.escape(c))
            else:
                parts = p[i + 1 : j].split(",")
                out.append("(?:" + "|".join(_glob(x) for x in parts) + ")")
                i = j + 1
                continue
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


@dataclass(frozen=True)
class Rule:
    regex: re.Pattern[str]
    include: bool
    deletable: bool
    text: str


def compile_rules(text: str) -> list[Rule]:
    rules = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("#include"):
            continue
        include = deletable = folded = False
        while True:
            if line.startswith("!"):
                include, line = True, line[1:]
            elif line.startswith("(?i)"):
                folded, line = True, line[4:]
            elif line.startswith("(?d)"):
                deletable, line = True, line[4:]
            else:
                break
        if not line:
            continue
        anchored = line.startswith("/")
        body = _glob(line.lstrip("/").rstrip("/"))
        prefix = "^" if anchored else "^(?:.*/)?"
        try:
            regex = re.compile(prefix + body + "(?:/.*)?$", re.IGNORECASE if folded else 0)
        except re.error:
            continue
        rules.append(Rule(regex, include, deletable, raw.strip()))
    return rules


class Matcher:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.rules = compile_rules(text)

    def ignored(self, path: str) -> bool:
        """path: "a/b/c.txt" vanaf de hoofdmap van de gedeelde map."""
        if ALWAYS.search(path):
            return True
        for rule in self.rules:
            if rule.regex.match(path):
                return not rule.include
        return False

    def deletable(self, path: str) -> bool:
        for rule in self.rules:
            if rule.regex.match(path):
                return rule.deletable
        return False
