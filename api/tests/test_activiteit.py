"""Activiteit (BACKLOG punt 32): app/activity.py en GET /api/v1/activity."""

from __future__ import annotations

import pytest

from tests.test_files import mkdir, new_user
from tests.test_nextcloud import app_password

pytestmark = pytest.mark.anyio

URL = "/api/v1/activity"
ME = "jonas@example.nl"
DAV = f"/remote.php/dav/files/{ME}/"


async def feed(client, headers, **params) -> list[dict]:
    r = await client.get(URL, headers=headers, params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


def lines(items: list[dict]) -> list[tuple[str, str]]:
    return [(i["action"], i["name"]) for i in items]


async def upload(client, headers, parent, name, data=b"x"):
    r = await client.put(
        f"/api/v1/files/{parent}/upload", params={"name": name}, content=data, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_eigen_boom_de_nieuwste_eerst(client, admin):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    root = me["root_id"]
    werk = await mkdir(client, headers, root, "Werk")
    archief = await mkdir(client, headers, root, "Archief")
    doc = await upload(client, headers, werk, "plan.txt")
    # Hernoemen, verplaatsen, nieuwe inhoud, weggooien en terugzetten
    assert (
        await client.patch(f"/api/v1/files/{doc}", json={"name": "plan2.txt"}, headers=headers)
    ).status_code == 200
    assert (
        await client.patch(f"/api/v1/files/{doc}", json={"parent_id": archief}, headers=headers)
    ).status_code == 200
    # Zelfde naam, zelfde map: niets veranderd, geen regel
    assert (
        await client.patch(f"/api/v1/files/{doc}", json={"name": "plan2.txt"}, headers=headers)
    ).status_code == 200
    r = await client.put(f"/api/v1/files/{doc}/content", content=b"nieuw", headers=headers)
    assert r.status_code in (200, 201), r.text
    assert (await client.delete(f"/api/v1/files/{doc}", headers=headers)).status_code == 204
    assert (await client.post(f"/api/v1/files/{doc}/restore", headers=headers)).status_code == 200

    items = await feed(client, headers)
    assert lines(items) == [
        ("restored", "plan2.txt"),
        ("deleted", "plan2.txt"),
        ("updated", "plan2.txt"),
        ("moved", "plan2.txt"),
        ("renamed", "plan2.txt"),
        ("created", "plan.txt"),
        ("created", "Archief"),
        ("created", "Werk"),
    ]
    renamed = items[4]
    assert renamed["detail"] == "plan.txt" and renamed["place"] == "Werk"
    assert items[3]["place"] == "Archief"
    assert all(i["mine"] and i["actor_name"] == "Jonas" for i in items)
    # Openen: bij een bestand de map erboven van nu, bij een map die map zelf
    assert items[0]["open"] == archief and items[-1]["open"] == werk

    # Per map: alleen wat in Werk gebeurde (en Werk zelf)
    assert lines(await feed(client, headers, folder=werk)) == [
        ("renamed", "plan2.txt"),
        ("created", "plan.txt"),
        ("created", "Werk"),
    ]
    # Pagina's met before
    first = (await client.get(URL, headers=headers, params={"limit": 3})).json()
    assert first["more"] is True and len(first["items"]) == 3
    rest = await feed(client, headers, before=first["items"][-1]["at"])
    assert lines(first["items"] + rest) == lines(items)

    # Definitief verwijderen staat er niet in; de oude regels blijven, zonder open
    assert (await client.delete(f"/api/v1/files/{doc}", headers=headers)).status_code == 204
    assert (await client.delete(f"/api/v1/trash/{doc}", headers=headers)).status_code in (200, 204)
    after = await feed(client, headers)
    assert lines(after)[0] == ("deleted", "plan2.txt")
    assert all(i["open"] is None for i in after if i["node_id"] == doc)


async def test_gedeelde_map_en_webdav(client, admin):
    headers, _ = admin
    me = (await client.get("/api/v1/auth/me", headers=headers)).json()
    eva = await new_user(client, headers, "eva@example.nl")
    gezin = await mkdir(client, headers, me["root_id"], "Gezin")
    prive = await mkdir(client, headers, me["root_id"], "Privé")
    r = await client.post(
        f"/api/v1/files/{gezin}/shares",
        json={"user_id": (await client.get("/api/v1/auth/me", headers=eva)).json()["id"],
              "permission": "write"},
        headers=headers,
    )  # fmt: skip
    assert r.status_code == 201, r.text
    await upload(client, headers, prive, "geheim.txt")
    # Eva zet iets in de gedeelde map; Jonas via WebDAV ook
    await upload(client, eva, gezin, "van-eva.txt")
    dav = await app_password(client, headers)
    assert (
        await client.put(DAV + "Gezin/van-jonas.txt", content=b"x", headers=dav)
    ).status_code == 201

    # Eva ziet alleen wat in Gezin gebeurde (plus haar eigen boom: leeg)
    mine = await feed(client, eva)
    assert lines(mine) == [
        ("created", "van-jonas.txt"),
        ("created", "van-eva.txt"),
        ("shared", "Gezin"),
        ("created", "Gezin"),
    ]
    assert mine[0]["actor_name"] == "Jonas" and not mine[0]["mine"]
    assert mine[1]["mine"] and mine[1]["actor_name"] == "eva"
    assert mine[2]["detail"] == "eva"
    assert mine[0]["open"] == gezin
    # Jonas ziet alles, ook wat Eva deed
    assert ("created", "van-eva.txt") in lines(await feed(client, headers))
    assert ("created", "geheim.txt") in lines(await feed(client, headers))
    # Per map: Privé is niet van Eva
    r = await client.get(URL, headers=eva, params={"folder": prive})
    assert r.status_code == 404
    assert len(await feed(client, eva, folder=gezin)) == 4
    # Filteren (punt 39): alleen wat anderen deden, alleen een soort, of beide
    r = await client.get(URL, headers=eva, params={"who": "others"})
    assert [(i["action"], i["name"]) for i in r.json()["items"]] == [
        ("created", "van-jonas.txt"),
        ("shared", "Gezin"),
        ("created", "Gezin"),
    ]
    r = await client.get(URL, headers=eva, params={"who": "me"})
    assert [i["name"] for i in r.json()["items"]] == ["van-eva.txt"]
    r = await client.get(URL, headers=eva, params=[("action", "shared"), ("action", "linked")])
    assert [i["action"] for i in r.json()["items"]] == ["shared"]
    r = await client.get(URL, headers=eva, params={"who": "others", "action": "created"})
    assert len(r.json()["items"]) == 2
    r = await client.get(URL, headers=eva, params={"action": "iets"})
    assert r.status_code == 422

    # Een openbare link staat erbij
    r = await client.post(
        f"/api/v1/files/{prive}/links", json={"permission": "read"}, headers=headers
    )
    assert r.status_code == 201
    top = (await feed(client, headers))[0]
    assert (top["action"], top["name"], top["detail"]) == ("linked", "Privé", "read")


async def test_zonder_aanmelding(client):
    assert (await client.get(URL)).status_code == 401
