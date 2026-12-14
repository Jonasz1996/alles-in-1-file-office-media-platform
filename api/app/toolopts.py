"""De `opts` van de zware tools (PDF, omzetten, collage, animatie, favicon) op één plek inlezen
(backlog-tools punt 103). Een JSON-object, hooguit MAX_DEPTH diep; al het andere is een
ValueError, die de routes als 422 invalid_input teruggeven. Zo geeft diep geneste JSON
(`[[[[...`) geen 500 meer: `json.loads` gooit dan RecursionError, geen ValueError."""

from __future__ import annotations

import json

MAX_DEPTH = 20


def depth(value: object) -> int:
    """Hoe diep lijsten en objecten in elkaar zitten (zonder recursie)."""
    deepest, stack = 0, [(value, 1)]
    while stack:
        item, level = stack.pop()
        if isinstance(item, dict):
            children = item.values()
        elif isinstance(item, list):
            children = item
        else:
            continue
        deepest = max(deepest, level)
        stack.extend((child, level + 1) for child in children)
    return deepest


def parse_opts(text: str | None) -> dict:
    try:
        value = json.loads(text or "{}")
    except (ValueError, RecursionError):
        raise ValueError("opts is geen JSON") from None
    if not isinstance(value, dict):
        raise ValueError("opts is geen object")
    if depth(value) > MAX_DEPTH:
        raise ValueError("opts is te diep genest")
    return value
