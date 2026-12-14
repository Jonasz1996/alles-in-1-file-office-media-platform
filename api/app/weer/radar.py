"""De neerslagradar (RainViewer, specificatie §2.3) via de server: de browser praat alleen met
media. Gratis plan sinds 1/1/2026: alleen het verleden (~2 uur, om de 10 minuten), zoom ≤ 7,
alleen kleurenschema Universal Blue (2), 100 aanroepen per minuut per IP, voor persoonlijk
gebruik; naamsvermelding "Radar: RainViewer".

Per frame en locatie maken we één beeld van SIZE×SIZE pixels met de locatie precies in het
midden: de tegels van 256 px op zoom ZOOM rond het punt, aan elkaar gezet en uitgesneden. De
web-app tekent er de landsgrenzen onder (eigen wereldkaart, geen tegels van buiten). Beelden
blijven in het geheugen (MAX_ITEMS), een frame verandert nooit meer.
"""

from __future__ import annotations

import asyncio
import io
import math
from collections import OrderedDict

from app.weer import bron as B

ZOOM = 7
TILE = 256
SIZE = 512
COLOR = 2  # Universal Blue: het enige schema van het gratis plan
OPTIONS = "1_0"  # vloeiend, geen sneeuwkleur
MAX_ITEMS = 300
ATTRIBUTION = "Radar: RainViewer.com"

_images: OrderedDict[str, bytes] = OrderedDict()
_locks: dict[str, asyncio.Lock] = {}
_limit = asyncio.Semaphore(4)


def world_px(lat: float, lon: float, zoom: int = ZOOM) -> tuple[float, float]:
    """Webmercator: het punt in pixels van de wereld op deze zoom (tegels van TILE px)."""
    n = TILE * (1 << zoom)
    x = (lon + 180.0) / 360.0 * n
    s = math.sin(math.radians(max(-85.0511, min(85.0511, lat))))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def tiles_for(
    lat: float, lon: float
) -> tuple[list[tuple[int, int]], tuple[int, int], tuple[int, int]]:
    """De tegels (x, y) die het venster van SIZE px rond het punt bedekken, de linkerbovenhoek
    van de eerste tegel in wereldpixels, en waar het venster in het mozaïek begint."""
    cx, cy = world_px(lat, lon)
    left, top = cx - SIZE / 2, cy - SIZE / 2
    x0, y0 = int(left // TILE), int(top // TILE)
    x1, y1 = int((left + SIZE - 1) // TILE), int((top + SIZE - 1) // TILE)
    tiles = [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
    return tiles, (x0 * TILE, y0 * TILE), (round(left - x0 * TILE), round(top - y0 * TILE))


def tile_url(host: str, path: str, x: int, y: int) -> str:
    n = 1 << ZOOM
    return f"{host}{path}/{TILE}/{ZOOM}/{x % n}/{y}/{COLOR}/{OPTIONS}.png"


async def image(host: str, path: str, lat: float, lon: float) -> bytes:
    """Het beeld van één frame rond (lat, lon), uit het geheugen of opgebouwd."""
    key = f"{path}|{lat:.2f}|{lon:.2f}"
    if key in _images:
        _images.move_to_end(key)
        return _images[key]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        if key in _images:
            return _images[key]
        from PIL import Image

        tiles, _, (ox, oy) = tiles_for(lat, lon)
        xs = sorted({x for x, _ in tiles})
        ys = sorted({y for _, y in tiles})
        mosaic = Image.new("RGBA", (len(xs) * TILE, len(ys) * TILE), (0, 0, 0, 0))

        async def one(x: int, y: int) -> None:
            if y < 0 or y >= (1 << ZOOM):
                return
            async with _limit:
                data = await B.fetch_bytes(tile_url(host, path, x, y))
            with Image.open(io.BytesIO(data)) as tile:
                mosaic.paste(tile.convert("RGBA"), ((x - xs[0]) * TILE, (y - ys[0]) * TILE))

        await asyncio.gather(*(one(x, y) for x, y in tiles))
        out = io.BytesIO()
        mosaic.crop((ox, oy, ox + SIZE, oy + SIZE)).save(out, "PNG", optimize=True)
        data = out.getvalue()
        _images[key] = data
        while len(_images) > MAX_ITEMS:
            _images.popitem(last=False)
        _locks.pop(key, None)
        return data
