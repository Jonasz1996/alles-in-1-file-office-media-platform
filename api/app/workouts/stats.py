"""Rekenwerk van Workouts: geschat maximum (1RM), volume en records per oefening."""

from __future__ import annotations

from dataclasses import dataclass


def e1rm(weight: float | None, reps: int | None) -> float | None:
    """Het geschatte maximum voor één herhaling (Epley): gewicht × (1 + herhalingen / 30).
    Eén herhaling is het gewicht zelf; boven 12 herhalingen wordt de schatting onbetrouwbaar en
    rekenen we niet."""
    if not weight or not reps or reps < 1 or reps > 12:
        return None
    if reps == 1:
        return round(weight, 2)
    return round(weight * (1 + reps / 30), 2)


@dataclass
class SetRow:
    reps: int | None
    weight: float | None
    seconds: int | None
    distance: float | None


@dataclass
class Point:
    """Wat één training voor één oefening opleverde."""

    best_weight: float | None
    best_e1rm: float | None
    volume: float
    max_reps: int | None
    sets: int
    seconds: int | None
    distance: float | None


def summarize(rows: list[SetRow]) -> Point:
    best_w: float | None = None
    best_e: float | None = None
    max_r: int | None = None
    vol = 0.0
    secs: int | None = None
    dist: float | None = None
    for r in rows:
        if r.weight is not None and r.weight > 0:
            best_w = r.weight if best_w is None else max(best_w, r.weight)
            if r.reps:
                vol += r.weight * r.reps
        e = e1rm(r.weight, r.reps)
        if e is not None:
            best_e = e if best_e is None else max(best_e, e)
        if r.reps is not None:
            max_r = r.reps if max_r is None else max(max_r, r.reps)
        if r.seconds:
            secs = (secs or 0) + r.seconds
        if r.distance:
            dist = (dist or 0.0) + r.distance
    return Point(
        best_weight=best_w,
        best_e1rm=best_e,
        volume=round(vol, 1),
        max_reps=max_r,
        sets=len(rows),
        seconds=secs,
        distance=dist,
    )
