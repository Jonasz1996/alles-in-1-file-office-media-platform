"""Een plugin voor de tests van app/plugins (tests/test_plugins.py): een router en een taak."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/demo-plugin")
runs: list[str] = []


@router.get("")
async def hello() -> dict:
    return {"hallo": "plugin"}


async def task(settings) -> None:
    runs.append("start")
    try:
        await asyncio.Event().wait()
    finally:
        runs.append("stop")


async def broken_task(settings) -> None:
    raise RuntimeError("kapot")
