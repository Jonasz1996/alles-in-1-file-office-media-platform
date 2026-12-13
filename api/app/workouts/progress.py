"""Progressie in een schema (migratie 0063): wat je de volgende keer doet.

Een item van een schema kan een progressie hebben (`WorkoutRoutineItem.progression`):

- ``linear``: lukte de vorige keer alles (alle sets gedaan met minstens de herhalingen), dan dit
  keer `weight_step` kg erbij; anders hetzelfde gewicht nog eens (zoals 5×5);
- ``double``: dubbele progressie binnen een bereik ("8-12"): eerst elke keer een herhaling meer;
  haalde je de vorige keer bij elke set de bovenkant, dan `weight_step` kg erbij en terug naar
  de onderkant;
- ``week``: zoals de regels van wger: elke `every` weken (vanaf het begin van het schema)
  `weight_step` kg en/of `reps_step` herhalingen erbij.

Zonder progressie: de herhalingen van het schema en het gewicht van het schema, anders dat van
de vorige keer.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

MODES = ("linear", "double", "week")


@dataclass
class Plan:
    reps: int | None
    weight: float | None
    # "up" = zwaarder dan de vorige keer, "more" = meer herhalingen, "same" = nog eens, None
    hint: str | None = None


def rep_range(reps: str) -> tuple[int | None, int | None]:
    parts = [p.strip() for p in reps.replace("–", "-").split("-")]
    nums = [int(p) for p in parts if p.isdigit()]
    if not nums:
        return None, None
    return nums[0], nums[-1]


def check(progression: dict[str, Any] | None) -> dict[str, Any] | None:
    """Een geldige progressie, of None."""
    if not progression or progression.get("mode") not in MODES:
        return None
    out: dict[str, Any] = {"mode": progression["mode"]}
    for key, lo, hi in (("weight_step", 0.0, 100.0), ("reps_step", 0, 20), ("every", 1, 52)):
        v = progression.get(key)
        if isinstance(v, int | float) and not isinstance(v, bool) and lo <= v <= hi:
            out[key] = int(v) if key != "weight_step" else round(float(v), 2)
    return out


def plan(
    sets: int,
    reps: str,
    weight: float | None,
    progression: dict[str, Any] | None,
    last: list[dict[str, Any]],
    weeks: int | None,
) -> Plan:
    """`last`: de gedane sets van de vorige keer ({reps, weight}); `weeks`: hele weken sinds het
    begin van het schema (None zonder begin)."""
    lo, hi = rep_range(reps)
    prog = check(progression) or {}
    step = float(prog.get("weight_step") or 0)
    last_w = max((s["weight"] for s in last if s.get("weight")), default=None)
    last_reps = [s.get("reps") or 0 for s in last]
    mode = prog.get("mode")
    if mode == "week":
        n = (weeks or 0) // int(prog.get("every") or 1)
        w = None if weight is None else round(weight + step * n, 2)
        r = None if lo is None else lo + int(prog.get("reps_step") or 0) * n
        return Plan(r, w, "up" if n and (step or prog.get("reps_step")) else None)
    if not last:
        return Plan(lo, weight)
    base = last_w if last_w is not None else weight
    if mode == "linear":
        ok = len(last) >= sets and all(r >= (lo or 0) for r in last_reps)
        if ok and base is not None and step:
            return Plan(lo, round(base + step, 2), "up")
        return Plan(lo, base, "same")
    if mode == "double" and lo is not None and hi is not None:
        top = len(last) >= sets and all(r >= hi for r in last_reps)
        if top and base is not None and step:
            return Plan(lo, round(base + step, 2), "up")
        nxt = min(hi, (min(last_reps) if last_reps else lo - 1) + 1)
        nxt = max(lo, nxt)
        return Plan(nxt, base, "more" if nxt > min(last_reps or [0]) else None)
    return Plan(lo, weight if weight is not None else base)


def weeks_between(start: Any, today: Any) -> int | None:
    if start is None:
        return None
    return max(0, math.floor((today - start).days / 7))
