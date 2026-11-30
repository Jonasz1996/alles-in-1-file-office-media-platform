"""De JSON voor de contracttests van de app opnieuw maken uit de modellen van de server.

Vanuit api/:  .venv/bin/python ../apps/android/tools/contract_fixtures.py ../apps/android/app/src/test/resources/api
Daarna: api/tests/test_app_contract.py en ContractTest.kt (JVM) moeten slagen.
"""

import json, sys, uuid
from datetime import datetime, timezone

sys.path.insert(0, ".")  # vanuit api/
from app.media.types import MediaHome, CardPage, ShowDetail, PlayOut, AlbumDetail

out = sys.argv[1]
U = lambda n: str(uuid.UUID(int=n))
card = lambda n, **k: {
    "node_id": U(n),
    "library_id": U(1),
    "title": f"Titel {n}",
    "kind": "movie",
    "poster": f"/api/v1/media/art/{'a' * 64}/w512.webp?sig=x",
    **k,
}
ep = lambda n, s, e: card(
    n,
    kind="episode",
    show_id=U(50),
    season=s,
    episode=e,
    progress={"position_ms": 1000, "duration_ms": 2000},
)
data = {
    "media_home": (
        MediaHome,
        {
            "libraries": [
                {
                    "id": U(1),
                    "name": "Films",
                    "kind": "movies",
                    "root_id": U(2),
                    "mine": True,
                    "item_count": 3,
                }
            ],
            "continue": [
                card(10, progress={"position_ms": 60000, "duration_ms": 6000000})
            ],
            "next_up": [ep(11, 1, 2)],
            "recent": [card(12, year=2024)],
            "released": [],
            "library_rows": [
                {
                    "library_id": U(1),
                    "name": "Films",
                    "kind": "movies",
                    "cards": [card(13)],
                }
            ],
        },
    ),
    "card_page": (
        CardPage,
        {"items": [card(20), card(21, watched=True)], "next": "abc"},
    ),
    "show_detail": (
        ShowDetail,
        {
            "show": {"id": U(50), "library_id": U(1), "title": "Serie", "year": 2020},
            "seasons": [
                {"season": 1, "episodes": [ep(30, 1, 1), ep(31, 1, 2)]},
                {"season": None, "episodes": [ep(32, 0, 1)]},
            ],
        },
    ),
    "play_out": (
        PlayOut,
        {
            "sid": "node1.abcdef",
            "mode": "remux",
            "reasons": ["container"],
            "urls": {"master": "master.m3u8", "map": "init.mp4"},
            "mime": "video/mp4",
            "duration_ms": 6000000,
            "start_ms": 60000,
            "tracks": {
                "audio": [
                    {
                        "index": 1,
                        "lang": "nld",
                        "codec": "aac",
                        "channels": 2,
                        "default": True,
                    }
                ],
                "subtitles": [
                    {"id": "e3", "lang": "nld", "label": "Nederlands", "default": True},
                    {"id": "x1", "label": "PGS", "state": "burn"},
                ],
            },
            "chapters": [
                {"start_ms": 0, "end_ms": 600000, "title": "Begin"},
                {"start_ms": 600000, "end_ms": 6000000},
            ],
            "intro_ms": [5000, 65000],
            "credits_ms": 5800000,
            "quality": {"current": "auto", "options": ["auto", 1080]},
            "started_at": datetime(
                2026, 11, 30, 12, 0, tzinfo=timezone.utc
            ).isoformat(),
            "expires_at": datetime(
                2026, 11, 30, 18, 0, tzinfo=timezone.utc
            ).isoformat(),
        },
    ),
    "album_detail": (
        AlbumDetail,
        {
            "album": {
                "id": U(60),
                "library_id": U(1),
                "title": "Album",
                "album_artist": "Artiest",
                "year": 1999,
                "track_count": 2,
                "duration_ms": 400000,
            },
            "tracks": [
                {
                    "node_id": U(61),
                    "title": "Een",
                    "artist": "Artiest",
                    "album_id": U(60),
                    "disc": 1,
                    "track": 1,
                    "duration_ms": 200000,
                }
            ],
        },
    ),
}
for name, (model, raw) in data.items():
    obj = model.model_validate(raw)
    with open(f"{out}/{name}.json", "w") as f:
        f.write(
            json.dumps(obj.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"
        )
    print(name, "ok")
