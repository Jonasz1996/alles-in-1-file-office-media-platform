"""Zoeken in een mediabibliotheek (client-apps, backlog): GET …/libraries/{id}/items?q=…
filtert op een stuk van de titel, zonder op hoofdletters te letten; % en _ zijn gewone tekens."""

from __future__ import annotations

import pytest

from app.media.items import title_pattern
from tests.test_media_contract import media_app  # noqa: F401
from tests.test_media_progress_api import films, w  # noqa: F401
from tests.test_media_scanner import world  # noqa: F401

pytestmark = pytest.mark.anyio


async def test_zoeken_op_titel(w, client):  # noqa: F811
    settings, jonas = w
    library_id, _ = await films(
        client, jonas, settings, ["Nemo (2003)", "Alien (1979)", "Aliens (1986)", "Up (2009)"]
    )

    async def found(q: str) -> list[str]:
        r = await client.get(
            f"/api/v1/media/libraries/{library_id}/items", params={"q": q}, headers=jonas
        )
        assert r.status_code == 200, r.text
        return sorted(c["title"] for c in r.json()["items"])

    assert await found("alien") == ["Alien", "Aliens"]
    assert await found("  NEMO ") == ["Nemo"]
    assert await found("%") == []  # geen joker: geen titel bevat een %
    assert await found("") == ["Alien", "Aliens", "Nemo", "Up"]  # leeg: alles
    r = await client.get(
        f"/api/v1/media/libraries/{library_id}/items", params={"q": "x" * 101}, headers=jonas
    )
    assert r.status_code == 422


def test_patroon_ontsnapt_jokers():
    assert title_pattern(" a%b_c ") == "%a\\%b\\_c%"
    assert title_pattern("back\\slash") == "%back\\\\slash%"
