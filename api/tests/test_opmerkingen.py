"""Opmerkingen bij mappen en bestanden (BACKLOG punt 33): app/routers/comments.py."""

from __future__ import annotations

import pytest

from tests.factories import code_of
from tests.test_files import mkdir, new_user, put

pytestmark = pytest.mark.anyio


def url(node: str) -> str:
    return f"/api/v1/files/{node}/comments"


async def me_of(client, headers) -> dict:
    return (await client.get("/api/v1/auth/me", headers=headers)).json()


async def test_gesprekje_met_melding(client, admin):
    headers, _ = admin
    jonas = await me_of(client, headers)
    eva = await new_user(client, headers, "eva@example.nl")
    bram = await new_user(client, headers, "bram@example.nl")
    gezin = await mkdir(client, headers, jonas["root_id"], "Gezin")
    r = await client.put(
        f"/api/v1/files/{gezin}/upload", params={"name": "foto.jpg"}, content=b"x", headers=headers
    )
    foto = r.json()["id"]
    r = await client.post(
        f"/api/v1/files/{gezin}/shares",
        json={"user_id": (await me_of(client, eva))["id"], "permission": "read"},
        headers=headers,
    )
    assert r.status_code == 201

    # Eva kijkt alleen, maar mag meepraten; Jonas krijgt een melding met een link naar de map
    r = await client.post(url(foto), json={"text": "  Mooie foto!  "}, headers=eva)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["text"] == "Mooie foto!" and first["mine"] and first["can_delete"]
    assert first["author_name"] == "eva"
    notes = (await client.get("/api/v1/notifications", headers=headers)).json()["items"]
    note = next(n for n in notes if n["kind"] == "comment")
    assert note["params"] == {"by": "eva", "name": "foto.jpg", "text": "Mooie foto!"}
    assert note["link"] == f"/map/{gezin}"
    # Wie schreef, krijgt geen melding
    eva_notes = (await client.get("/api/v1/notifications", headers=eva)).json()["items"]
    assert not any(n["kind"] == "comment" for n in eva_notes)

    r = await client.post(url(foto), json={"text": "Dank je"}, headers=headers)
    assert r.status_code == 201
    eva_notes = (await client.get("/api/v1/notifications", headers=eva)).json()["items"]
    assert any(n["kind"] == "comment" and n["params"]["by"] == "Jonas" for n in eva_notes)

    # De oudste eerst; de eigenaar mag alles weghalen, Eva alleen de hare
    r = await client.get(url(foto), headers=eva)
    body = r.json()
    assert [c["text"] for c in body["comments"]] == ["Mooie foto!", "Dank je"]
    assert [c["can_delete"] for c in body["comments"]] == [True, False]
    assert body["more"] is False
    own = (await client.get(url(foto), headers=headers)).json()["comments"]
    assert [c["can_delete"] for c in own] == [True, True]
    second = own[1]["id"]
    r = await client.delete(f"/api/v1/comments/{second}", headers=eva)
    assert r.status_code == 403 and code_of(r) == "not_yours"
    assert (
        await client.delete(f"/api/v1/comments/{first['id']}", headers=headers)
    ).status_code == 204
    assert [c["text"] for c in (await client.get(url(foto), headers=eva)).json()["comments"]] == [
        "Dank je"
    ]

    # Bram ziet het niet: 404, ook voor weghalen
    assert (await client.get(url(foto), headers=bram)).status_code == 404
    assert (await client.post(url(foto), json={"text": "hoi"}, headers=bram)).status_code == 404
    assert (await client.delete(f"/api/v1/comments/{second}", headers=bram)).status_code == 404

    # Leeg of te lang
    r = await client.post(url(foto), json={"text": "   "}, headers=eva)
    assert r.status_code == 422 and code_of(r) == "comment_empty"
    r = await client.post(url(foto), json={"text": "x" * 2001}, headers=eva)
    assert r.status_code == 422

    # Ook onder een map; weg met de node
    r = await client.post(url(gezin), json={"text": "Voor de hele familie"}, headers=headers)
    assert r.status_code == 201
    assert (await client.delete(f"/api/v1/files/{foto}", headers=headers)).status_code == 204
    assert (await client.delete(f"/api/v1/trash/{foto}", headers=headers)).status_code == 204
    assert (await client.delete(f"/api/v1/comments/{second}", headers=headers)).status_code == 404


async def test_aantal_in_de_lijst(client, admin):
    """BACKLOG punt 38: elk bestand in de maplijst zegt hoeveel opmerkingen erbij staan."""
    headers, _ = admin
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    a = (await put(client, headers, root, "a.txt", b"a")).json()["id"]
    await put(client, headers, root, "b.txt", b"b")
    for text in ("een", "twee"):
        r = await client.post(f"/api/v1/files/{a}/comments", json={"text": text}, headers=headers)
        assert r.status_code == 201, r.text
    children = (await client.get(f"/api/v1/files/{root}/children", headers=headers)).json()
    counts = {c["name"]: c["comments"] for c in children["children"]}
    assert counts["a.txt"] == 2 and counts["b.txt"] == 0


async def test_hooguit_per_minuut(client, admin, monkeypatch):
    """BACKLOG punt 40: na PER_MINUTE opmerkingen in een minuut: 429 rate_limited."""
    from app.routers import comments

    headers, _ = admin
    monkeypatch.setattr(comments, "PER_MINUTE", 3)
    root = (await client.get("/api/v1/files/root", headers=headers)).json()["folder"]["id"]
    a = (await put(client, headers, root, "a.txt", b"a")).json()["id"]
    for i in range(3):
        r = await client.post(f"/api/v1/files/{a}/comments", json={"text": f"{i}"}, headers=headers)
        assert r.status_code == 201
    r = await client.post(f"/api/v1/files/{a}/comments", json={"text": "te veel"}, headers=headers)
    assert r.status_code == 429 and code_of(r) == "rate_limited"
    assert r.headers["Retry-After"] == "60"


async def test_vermelden(client, admin):
    """@Naam (BACKLOG punt 49): wie genoemd is, krijgt een mention; de rest een comment."""
    headers, _ = admin
    jonas = await me_of(client, headers)
    eva = await new_user(client, headers, "eva@example.nl")
    bram = await new_user(client, headers, "bram@example.nl")
    vreemd = await new_user(client, headers, "vreemd@example.nl")
    gezin = await mkdir(client, headers, jonas["root_id"], "Gezin")
    for who in (eva, bram):
        r = await client.post(
            f"/api/v1/files/{gezin}/shares",
            json={"user_id": (await me_of(client, who))["id"], "permission": "read"},
            headers=headers,
        )
        assert r.status_code == 201

    # Wie het ziet, staat bij people (ook de eigenaar), wie het niet ziet niet
    body = (await client.get(url(gezin), headers=eva)).json()
    assert [p["name"] for p in body["people"]] == ["bram", "eva", "Jonas"]

    text = "Hoi @Eva, kijk eens. @vreemd en @Jonasje tellen niet; mail@bram ook niet"
    r = await client.post(url(gezin), json={"text": text}, headers=headers)
    assert r.status_code == 201

    def kinds(items: list[dict]) -> list[str]:
        return [n["kind"] for n in items if n["kind"] in ("comment", "mention")]

    async def notes(who) -> list[dict]:
        return (await client.get("/api/v1/notifications", headers=who)).json()["items"]

    assert kinds(await notes(eva)) == ["mention"]
    assert kinds(await notes(bram)) == ["comment"]
    assert kinds(await notes(vreemd)) == []
    [m] = [n for n in await notes(eva) if n["kind"] == "mention"]
    assert m["params"]["by"] == "Jonas" and m["link"] == f"/map/{gezin}"


def test_mentioned_langste_naam_wint():
    import uuid

    from app.routers.comments import Person, mentioned

    eva, evap = Person(id=uuid.uuid4(), name="Eva"), Person(id=uuid.uuid4(), name="Eva Peeters")
    assert mentioned("@Eva Peeters, hoi", [eva, evap]) == {evap.id}
    assert mentioned("@eva en @Eva Peeters", [eva, evap]) == {eva.id, evap.id}
    assert mentioned("@@Eva", [eva]) == set()
    assert mentioned("(@Eva)", [eva]) == {eva.id}
