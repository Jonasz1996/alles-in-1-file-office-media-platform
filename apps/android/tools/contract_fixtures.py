"""De JSON voor de contracttests van de app opnieuw maken uit de modellen van de server.

Vanuit api/:  .venv/bin/python ../apps/android/tools/contract_fixtures.py ../apps/android/app/src/test/resources/api
Daarna: api/tests/test_app_contract.py en ContractTest.kt (JVM) moeten slagen.
Schrijft ook de JSON van de desktop-app naar apps/desktop/src-tauri/contract (cargo test).
"""

import json, sys, uuid
from datetime import datetime, timezone

sys.path.insert(0, ".")  # vanuit api/
from app.media.types import MediaHome, CardPage, ShowDetail, PlayOut, AlbumDetail, Item
from app.routers.iptv import Channels
from app.routers.media_profiles import ProfilesOut
from app.routers.media_suboffset import SubOffsetOut
from app.routers.shares import ShareOut, SharedItem
from app.search.types import SearchPage
from app.routers.files import NodeOut, VersionOut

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
            "continue": [card(10, progress={"position_ms": 60000, "duration_ms": 6000000})],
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
            "source": {"container": "matroska", "video": "avc1.640028", "audio": "ac-3", "audio_channels": 6},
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
            "started_at": datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc).isoformat(),
            "expires_at": datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc).isoformat(),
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
    # De speler leest een item als Card (titel, serie, volgende aflevering)
    "item": (
        Item,
        {
            **ep(40, 2, 3),
            "year": 2021,
            "overview": "Een aflevering.",
            "duration_ms": 2400000,
            "streams": [{"index": 0, "type": "video", "codec": "hevc"}],
            "subtitles": [{"id": "e2", "lang": "nld", "label": "Nederlands", "kind": "text"}],
        },
    ),
    "live_channels": (
        Channels,
        {
            "configured": True,
            "groups": ["Nieuws"],
            "channels": [
                {
                    "id": U(70),
                    "key": "a" * 32,
                    "name": "Een",
                    "number": 1,
                    "group": "Nieuws",
                    "xmltv_id": "een.be",
                    "logo": None,
                    "favorite": True,
                    "now": {
                        "id": 1,
                        "start": datetime(2026, 11, 30, 19, 0, tzinfo=timezone.utc).isoformat(),
                        "stop": datetime(2026, 11, 30, 19, 45, tzinfo=timezone.utc).isoformat(),
                        "title": "Journaal",
                    },
                    "next": {
                        "id": 2,
                        "start": datetime(2026, 11, 30, 19, 45, tzinfo=timezone.utc).isoformat(),
                        "stop": datetime(2026, 11, 30, 20, 30, tzinfo=timezone.utc).isoformat(),
                        "title": "Weer",
                        "episode": "S1E2",
                    },
                },
                {
                    "id": U(71),
                    "key": "b" * 32,
                    "name": "Zonder gids",
                    "number": None,
                    "group": None,
                    "xmltv_id": None,
                    "logo": None,
                    "favorite": False,
                },
            ],
        },
    ),
    "profiles": (
        ProfilesOut,
        {
            "current": "self",
            "max_age": None,
            "can_manage": True,
            "profiles": [
                {"id": "self", "name": "Jonas", "max_age": None, "has_pin": False},
                {"id": U(80).replace("-", ""), "name": "Kids", "max_age": 12, "has_pin": True},
            ],
        },
    ),
    # Eén vertraging zoals GET …/sub-offset/{node} ze in een lijst geeft, en de app ze terug PUT
    "sub_offset": (SubOffsetOut, {"sub_id": "e3", "label": "Nederlands", "offset_ms": -1250}),
    # Een publieke link zoals POST /files/{id}/links hem geeft (Android 0.2.44, Link delen)
    "share_link": (
        ShareOut,
        {
            "id": U(90),
            "node_id": U(91),
            "type": "link",
            "permission": "read",
            "created_at": "2026-11-30T12:00:00Z",
            "expires_at": None,
            "link": {"url": "/s/" + "t" * 43, "label": "Android", "has_password": False},
        },
    ),
    # Eén regel van GET /shared-with-me (Android 0.2.50, Gedeeld met mij)
    "shared_item": (
        SharedItem,
        {
            "share_id": U(92),
            "node": {
                "id": U(93),
                "parent_id": None,
                "name": "Vakantie 2026",
                "kind": "dir",
                "mime": None,
                "size": 0,
                "etag": "e93",
                "created_at": "2026-11-30T12:00:00Z",
                "modified_at": "2026-11-30T12:00:00Z",
                "deleted_at": None,
                "permission": "read",
                "owner": {"id": U(94), "display_name": "Ines"},
                "shared": True,
            },
            "permission": "read",
            "via": "user",
            "owner": {"id": U(94), "display_name": "Ines"},
            "created_at": "2026-11-30T12:00:00Z",
        },
    ),
    # Eén pagina van GET /search (Android 0.2.53, bestanden zoeken), na ronde B
    "file_search": (
        SearchPage,
        {
            "results": [
                {
                    "node": {
                        "id": U(95),
                        "parent_id": U(96),
                        "name": "offerte.pdf",
                        "kind": "file",
                        "mime": "application/pdf",
                        "size": 12345,
                        "etag": "e95",
                        "created_at": "2026-11-30T12:00:00Z",
                        "modified_at": "2026-11-30T12:00:00Z",
                        "deleted_at": None,
                    },
                    "path": [{"id": U(2), "name": "Jonas"}, {"id": U(96), "name": "Werk"}],
                    "match": "text",
                    "snippet": [{"t": "de ", "m": False}, {"t": "offerte", "m": True}],
                }
            ],
            "more": True,
            "offset": 0,
            "after": 4242,
            "ranked": True,
        },
    ),
    # Eén regel van GET /trash (Android 0.2.51, prullenbak): met deleted_at
    "trash_node": (
        NodeOut,
        {
            "id": U(97),
            "parent_id": U(2),
            "name": "oud.txt",
            "kind": "file",
            "mime": "text/plain",
            "size": 12,
            "etag": "e97",
            "created_at": "2026-11-30T12:00:00Z",
            "modified_at": "2026-11-30T12:00:00Z",
            "deleted_at": "2026-11-30T20:15:00Z",
        },
    ),
    # Eén versie van GET /files/{id}/versions (Android 0.2.57)
    "version": (
        VersionOut,
        {
            "id": U(98),
            "size": 2048,
            "created_at": "2026-11-29T09:00:00Z",
            "replaced_at": "2026-11-30T10:30:00Z",
            "replaced_by": {"id": U(94), "display_name": "Ines"},
        },
    ),
}
for name, (model, raw) in data.items():
    obj = model.model_validate(raw)
    with open(f"{out}/{name}.json", "w") as f:
        f.write(json.dumps(obj.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n")
    print(name, "ok")

# De desktop-app (desktop 0.2.4): inloggen en een map lezen
from app.routers.auth import Tokens  # noqa: E402
from app.routers.files import Listing  # noqa: E402

desktop = __import__("pathlib").Path(__file__).resolve().parents[2] / "desktop/src-tauri/contract"
T = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc).isoformat()
node = lambda n, name, kind, **k: {
    "id": U(n),
    "parent_id": U(2) if n != 2 else None,
    "name": name,
    "kind": kind,
    "mime": None if kind == "dir" else "text/plain",
    "size": 0 if kind == "dir" else 12,
    "etag": f"e{n}",
    "created_at": T,
    "modified_at": T,
    "deleted_at": None,
    **k,
}
desktop_data = {
    "tokens": (
        Tokens,
        {
            "access_token": "a.b.c",
            "refresh_token": "r",
            "expires_in": 900,
            "user": {
                "id": U(7),
                "email": "test@example.com",
                "display_name": "Test",
                "role": "user",
                "quota_bytes": 0,
                "root_id": U(2),
            },
        },
    ),
    "listing": (
        Listing,
        {
            "folder": node(2, "Thuis", "dir"),
            "path": [node(2, "Thuis", "dir")],
            "children": [node(3, "Foto's", "dir"), node(4, "notitie.txt", "file")],
            "total": 2,
        },
    ),
}
for name, (model, raw) in desktop_data.items():
    obj = model.model_validate(raw)
    (desktop / f"{name}.json").write_text(
        json.dumps(obj.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    print("desktop", name, "ok")
