"""Het menu van een gebruiker: vastgepinde apps (tabbladbalk, testronde 8/12, routers/menu.py)."""

from __future__ import annotations

import pytest

from app.security import login_limiter
from tests.factories import PASSWORD, create_user, maker

pytestmark = pytest.mark.anyio
URL = "/api/v1/menu"


async def login(client, email: str) -> dict[str, str]:
    login_limiter.reset()
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_favorieten_per_gebruiker(client, admin, settings):
    headers, _ = admin
    assert (await client.get(URL)).status_code == 401
    assert (await client.get(URL, headers=headers)).json() == {"favorites": []}
    r = await client.put(URL, headers=headers, json={"favorites": ["budget", "taken", "browser"]})
    assert r.status_code == 200 and r.json() == {"favorites": ["budget", "taken", "browser"]}
    assert (await client.get(URL, headers=headers)).json()["favorites"] == [
        "budget",
        "taken",
        "browser",
    ]
    # Een andere gebruiker heeft zijn eigen lijst
    async with maker(settings)() as s:
        await create_user(s, "eva@voorbeeld.nl")
        await s.commit()
    eva = await login(client, "eva@voorbeeld.nl")
    assert (await client.get(URL, headers=eva)).json() == {"favorites": []}
    await client.put(URL, headers=eva, json={"favorites": ["fotos"]})
    assert (await client.get(URL, headers=headers)).json()["favorites"][0] == "budget"
    # Leeg maken
    assert (await client.put(URL, headers=headers, json={"favorites": []})).status_code == 200
    assert (await client.get(URL, headers=headers)).json() == {"favorites": []}


async def test_favorieten_geldig(client, admin):
    headers, _ = admin
    for bad in (
        ["a"] * 2,  # dubbel
        [f"app-{i}" for i in range(7)],  # meer dan 6
        ["Budget"],  # hoofdletter
        ["../x"],
        ["x" * 41],
    ):
        r = await client.put(URL, headers=headers, json={"favorites": bad})
        assert r.status_code == 422, bad
