"""Het contract met de Android-app (client-apps 0.2.18).

De JSON in apps/android/app/src/test/resources/api/ is wat de server geeft; de JVM-tests van de
app (ContractTest.kt) decoderen dezelfde bestanden. Deze test controleert de serverkant: elk
bestand is nog geldig voor het model, en elk veld erin bestaat nog (een hernoemd of weggehaald
veld valt hier op, voor de app het merkt). Een nieuw veld met een standaardwaarde mag; een
nieuw verplicht veld of een ander type niet zonder het bestand (en de app) bij te werken.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.media.types import AlbumDetail, CardPage, Item, MediaHome, PlayOut, ShowDetail
from app.routers.auth import Tokens
from app.routers.files import Listing, NodeOut, VersionOut
from app.routers.iptv import Channels
from app.routers.media_profiles import ProfilesOut
from app.routers.media_suboffset import SubOffsetIn, SubOffsetOut
from app.routers.shares import SharedItem, ShareOut
from app.search.types import SearchPage

FIXTURES = Path(__file__).resolve().parents[2] / "apps/android/app/src/test/resources/api"
# De desktop-app (cargo test, api.rs): inloggen en een map
DESKTOP = Path(__file__).resolve().parents[2] / "apps/desktop/src-tauri/contract"
DESKTOP_MODELS = {"tokens": Tokens, "listing": Listing}
MODELS = {
    "media_home": MediaHome,
    "card_page": CardPage,
    "show_detail": ShowDetail,
    "play_out": PlayOut,
    "album_detail": AlbumDetail,
    "item": Item,
    "live_channels": Channels,
    "profiles": ProfilesOut,
    "sub_offset": SubOffsetOut,
    "share_link": ShareOut,
    "shared_item": SharedItem,
    "file_search": SearchPage,
    "trash_node": NodeOut,
    "version": VersionOut,
}


def _missing(expected, actual, path="") -> list[str]:
    """De paden uit `expected` die in `actual` ontbreken of een andere waarde hebben."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [path or "/"]
        out: list[str] = []
        for key, value in expected.items():
            if key not in actual:
                out.append(f"{path}/{key}")
            else:
                out += _missing(value, actual[key], f"{path}/{key}")
        return out
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [path]
        out = []
        for i, (e, a) in enumerate(zip(expected, actual, strict=True)):
            out += _missing(e, a, f"{path}/{i}")
        return out
    return [] if expected == actual else [path]


@pytest.mark.skipif(not FIXTURES.is_dir(), reason="de apps staan niet in deze checkout")
@pytest.mark.parametrize("name", sorted(MODELS))
def test_contract_met_de_app(name: str):
    raw = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))
    model = MODELS[name].model_validate(raw)
    assert _missing(raw, model.model_dump(mode="json")) == []


def test_alle_bestanden_hebben_een_model():
    if not FIXTURES.is_dir():
        pytest.skip("de apps staan niet in deze checkout")
    assert {p.stem for p in FIXTURES.glob("*.json")} == set(MODELS)


@pytest.mark.skipif(not DESKTOP.is_dir(), reason="de apps staan niet in deze checkout")
@pytest.mark.parametrize("name", sorted(DESKTOP_MODELS))
def test_contract_met_de_desktop_app(name: str):
    raw = json.loads((DESKTOP / f"{name}.json").read_text("utf-8"))
    model = DESKTOP_MODELS[name].model_validate(raw)
    assert _missing(raw, model.model_dump(mode="json")) == []


@pytest.mark.skipif(not FIXTURES.is_dir(), reason="de apps staan niet in deze checkout")
def test_de_app_stuurt_een_geldige_vertraging():
    """De app (SubOffset in Models.kt) PUT dezelfde velden terug als ze leest."""
    raw = json.loads((FIXTURES / "sub_offset.json").read_text("utf-8"))
    assert SubOffsetIn.model_validate(raw).offset_ms == -1250
