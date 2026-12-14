"""De lijst van een map doet een vast aantal queries (BACKLOG punt 24): niet meer per kind en niet
meer per map erboven. Voor een gedeelde map: tests/test_shares.py
(test_lijst_van_een_gedeelde_map_zonder_query_per_bestand)."""

from __future__ import annotations

import pytest

from tests.test_files import mkdir, put
from tests.test_search import count_queries

pytestmark = pytest.mark.anyio


async def test_vast_aantal_queries_per_maplijst(client, admin, settings):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    ondiep = await mkdir(client, headers, me["root_id"], "ondiep")
    diep = me["root_id"]
    for i in range(8):
        diep = await mkdir(client, headers, diep, f"laag {i}")
    for folder, count in ((ondiep, 2), (diep, 30)):
        for i in range(count):
            await put(client, headers, folder, f"bestand {i}.txt", f"{folder}{i}".encode())
        await mkdir(client, headers, folder, "sub")

    async def statements(url):
        with count_queries(settings) as seen:
            r = await client.get(url, headers=headers)
        assert r.status_code == 200, r.text
        return seen

    weinig = await statements(f"/api/v1/files/{ondiep}/children")
    veel = await statements(f"/api/v1/files/{diep}/children")
    assert len(weinig) == len(veel), "\n----\n".join(veel)
    paged = await statements(f"/api/v1/files/{diep}/children?limit=10")
    assert len(paged) <= len(veel) + 1, "\n----\n".join(paged)
