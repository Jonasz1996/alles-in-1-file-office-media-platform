"""Gesprekken (plugin gesprekken; routers/gesprekken.py, app/gesprekken.py): 1-op-1 en groepen,
berichten, gelezen-status, bestanden delen, oproepen (signalen), meldingen; uit = 404."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import time
import uuid

import pytest
from sqlalchemy import select

from app import events, plugins
from app import gesprekken as calls_mod
from app.main import app
from app.models import ChatMessage, Notification, Share
from app.notify_text import text
from app.plugins import catalog, runtime
from tests.factories import maker
from tests.test_files import new_user, put, root

pytestmark = pytest.mark.anyio
API = "/api/v1/gesprekken"


def test_manifest():
    p = catalog.by_id()["gesprekken"]
    assert p.builtin and p.default_on and p.migrations == ("0050",)
    assert p.tasks == ("app.gesprekken:loop",)
    assert {o.key for o in p.options} == {"turn", "turn_secret", "stun"}


def test_meldingstekst():
    assert text("chat", {"from": "Ines", "group": "", "text": "Hoi"})[1] == "Ines: Hoi"
    assert text("chat", {"from": "Ines", "group": "Thuis", "text": "Hoi"})[1] == (
        "Ines in Thuis: Hoi"
    )
    assert text("call", {"from": "Ines", "media": "video", "group": "", "missed": False})[0] == (
        "call.video"
    )
    assert text("call", {"from": "Ines", "missed": True})[1] == "Gemiste oproep van Ines"


def test_ice_turn_rest():
    user = uuid.uuid4()
    servers = calls_mod.ice_servers(
        {"turn": "turn:a:3478, turn:a:3478?transport=tcp", "turn_secret": "s3", "stun": ""}, user
    )
    [turn] = servers
    assert turn["urls"] == ["turn:a:3478", "turn:a:3478?transport=tcp"]
    expires, who = turn["username"].split(":")
    assert int(expires) > time.time() + 3600 and who == user.hex[:16]
    good = hmac.new(b"s3", turn["username"].encode(), hashlib.sha1).digest()
    assert turn["credential"] == base64.b64encode(good).decode()
    # Zonder geheim geen TURN; STUN los
    assert calls_mod.ice_servers({"turn": "turn:a", "stun": "stun:a:3478"}, user) == [
        {"urls": ["stun:a:3478"]}
    ]


@pytest.fixture
async def rt(settings, client):
    r = runtime.Runtime(app, settings)
    app.state.plugins = r
    await r.start()
    yield r
    await r.stop()
    del app.state.plugins
    calls_mod.calls.clear()


async def me(client, headers) -> str:
    return (await client.get("/api/v1/auth/me", headers=headers)).json()["id"]


class Listen:
    """Wat een gebruiker live binnenkrijgt (app.events)."""

    def __init__(self, user_id: str):
        self.sub = events.hub.subscribe(uuid.UUID(user_id))
        self.got: list[dict] = []

    def take(self, type: str | None = None) -> list[dict]:
        while not self.sub.queue.empty():
            event = self.sub.queue.get_nowait()
            if event is not None:
                self.got.append(event)
        found = [e for e in self.got if type is None or e["type"] == type]
        self.got = [e for e in self.got if e not in found]
        return found

    def close(self):
        self.sub.__exit__()


async def test_chatten_gelezen_bewerken(client, admin, settings, rt):
    jonas, _ = admin
    ines = await new_user(client, jonas, "ines@example.nl")
    jarno = await new_user(client, jonas, "jarno@example.nl")
    jonas_id, ines_id, _ = (
        await me(client, jonas),
        await me(client, ines),
        await me(client, jarno),
    )

    # 1-op-1: twee keer vragen geeft hetzelfde gesprek
    r = await client.post(API, json={"user_ids": [ines_id]}, headers=jonas)
    assert r.status_code == 201, r.text
    room = r.json()
    assert room["kind"] == "direct" and room["title"] == "ines"
    again = await client.post(API, json={"user_ids": [jonas_id]}, headers=ines)
    assert again.json()["id"] == room["id"] and again.json()["title"] == "Jonas"
    rid = room["id"]

    # Jarno ziet het niet
    assert (await client.get(f"{API}/{rid}", headers=jarno)).status_code == 404
    assert (await client.get(f"{API}/{rid}/berichten", headers=jarno)).status_code == 404

    live = Listen(ines_id)
    try:
        r = await client.post(
            f"{API}/{rid}/berichten", json={"body": "  Hoi Ines  "}, headers=jonas
        )
        assert r.status_code == 201, r.text
        first = r.json()
        assert first["body"] == "Hoi Ines" and first["name"] == "Jonas"
        [event] = live.take("chat.message")
        assert event["data"]["message"]["id"] == first["id"]
        # Ines is live verbonden: geen melding
        async with maker(settings)() as s:
            assert not (
                await s.scalars(select(Notification).where(Notification.kind == "chat"))
            ).all()
    finally:
        live.close()
    # Nu niet verbonden: wel een melding met link
    await client.post(f"{API}/{rid}/berichten", json={"body": "Ben je er?"}, headers=jonas)
    async with maker(settings)() as s:
        [n] = (await s.scalars(select(Notification).where(Notification.kind == "chat"))).all()
        assert n.params["text"] == "Ben je er?" and n.link == f"/gesprekken/{rid}"
    assert (
        await client.post(f"{API}/{rid}/berichten", json={"body": "  "}, headers=jonas)
    ).status_code == 422

    rooms = (await client.get(API, headers=ines)).json()
    assert rooms[0]["unread"] == 2 and rooms[0]["last"]["body"] == "Ben je er?"
    # Lezen: ontvangen gaat mee, de lijst telt niets meer
    msgs = (await client.get(f"{API}/{rid}/berichten", headers=ines)).json()
    assert [m["body"] for m in msgs] == ["Hoi Ines", "Ben je er?"]
    # Tijden altijd met tijdzone (SQLite geeft ze zonder terug)
    assert msgs[0]["at"].endswith(("Z", "+00:00")) and rooms[0]["last_at"].endswith(("Z", "+00:00"))
    live = Listen(jonas_id)
    try:
        r = await client.post(f"{API}/{rid}/gelezen", json={"id": msgs[-1]["id"]}, headers=ines)
        assert r.status_code == 204
        [event] = live.take("chat.read")
        assert event["data"]["read_id"] == msgs[-1]["id"] and event["data"]["user_id"] == ines_id
    finally:
        live.close()
    rooms = (await client.get(API, headers=ines)).json()
    assert rooms[0]["unread"] == 0
    members = {m["id"]: m for m in rooms[0]["members"]}
    assert members[ines_id]["read_id"] == msgs[-1]["id"]
    # Terug gaat niet; verder dan het laatste ook niet
    await client.post(f"{API}/{rid}/gelezen", json={"id": 1}, headers=ines)
    await client.post(f"{API}/{rid}/gelezen", json={"id": 10**9}, headers=ines)
    room = (await client.get(f"{API}/{rid}", headers=ines)).json()
    assert {m["id"]: m for m in room["members"]}[ines_id]["read_id"] == msgs[-1]["id"]

    # Bewerken en weghalen: alleen je eigen bericht
    url = f"{API}/{rid}/berichten/{first['id']}"
    assert (await client.patch(url, json={"body": "x"}, headers=ines)).status_code == 403
    r = await client.patch(url, json={"body": "Hoi Ines!"}, headers=jonas)
    assert r.json()["body"] == "Hoi Ines!" and r.json()["edited_at"]
    assert (await client.delete(url, headers=jonas)).status_code == 204
    msgs = (await client.get(f"{API}/{rid}/berichten", headers=ines)).json()
    assert msgs[0]["deleted"] and msgs[0]["body"] == ""

    # Paginering: voor en na
    for i in range(5):
        await client.post(f"{API}/{rid}/berichten", json={"body": f"b{i}"}, headers=ines)
    page = (await client.get(f"{API}/{rid}/berichten", params={"limit": 2}, headers=jonas)).json()
    assert [m["body"] for m in page] == ["b3", "b4"]
    older = (
        await client.get(
            f"{API}/{rid}/berichten", params={"voor": page[0]["id"], "limit": 2}, headers=jonas
        )
    ).json()
    assert [m["body"] for m in older] == ["b1", "b2"]
    newer = (
        await client.get(f"{API}/{rid}/berichten", params={"na": older[-1]["id"]}, headers=jonas)
    ).json()
    assert [m["body"] for m in newer] == ["b3", "b4"]

    # Dempen: dan geen melding meer
    await client.patch(f"{API}/{rid}", json={"muted": True}, headers=jonas)
    async with maker(settings)() as s:
        before = len(
            (await s.scalars(select(Notification).where(Notification.kind == "chat"))).all()
        )
    await client.post(f"{API}/{rid}/berichten", json={"body": "stil"}, headers=ines)
    async with maker(settings)() as s:
        after = len(
            (await s.scalars(select(Notification).where(Notification.kind == "chat"))).all()
        )
    assert after == before


async def test_groep_leden_en_bestanden(client, admin, settings, rt):
    jonas, _ = admin
    ines = await new_user(client, jonas, "ines@example.nl")
    jarno = await new_user(client, jonas, "jarno@example.nl")
    annick = await new_user(client, jonas, "annick@example.nl")
    ines_id, jarno_id, annick_id = (
        await me(client, ines),
        await me(client, jarno),
        await me(client, annick),
    )

    r = await client.post(
        API, json={"user_ids": [ines_id, jarno_id], "title": "Familie"}, headers=jonas
    )
    group = r.json()
    assert group["kind"] == "group" and group["title"] == "Familie" and group["role"] == "admin"
    gid = group["id"]
    assert len(group["members"]) == 3

    # Alleen de beheerder voegt toe of hernoemt
    r = await client.post(f"{API}/{gid}/leden", json={"user_ids": [annick_id]}, headers=ines)
    assert r.status_code == 403
    r = await client.post(f"{API}/{gid}/leden", json={"user_ids": [annick_id]}, headers=jonas)
    assert len(r.json()["members"]) == 4
    r = await client.patch(f"{API}/{gid}", json={"title": "Gezin"}, headers=jonas)
    assert r.json()["title"] == "Gezin"
    msgs = (await client.get(f"{API}/{gid}/berichten", headers=annick)).json()
    assert [m["meta"]["event"] for m in msgs if m["kind"] == "system"] == ["added", "renamed"]

    # Een bestand delen: de anderen krijgen een deling om te bekijken
    root_id = (await root(client, jonas))["folder"]["id"]
    r = await put(client, jonas, root_id, "foto.jpg", b"\xff\xd8\xff" + b"0" * 50)
    file_id = r.json()["id"]
    r = await client.post(
        f"{API}/{gid}/berichten", json={"node_id": file_id, "body": "kijk"}, headers=jonas
    )
    assert r.status_code == 201, r.text
    sent = r.json()
    assert (
        sent["kind"] == "file" and sent["file"]["name"] == "foto.jpg" and sent["file"]["available"]
    )
    async with maker(settings)() as s:
        shares = (await s.scalars(select(Share).where(Share.node_id == uuid.UUID(file_id)))).all()
    assert {str(sh.grantee_id) for sh in shares} == {ines_id, jarno_id, annick_id}
    assert all(sh.permission == "read" for sh in shares)
    seen = (await client.get(f"{API}/{gid}/berichten", headers=ines)).json()
    assert seen[-1]["file"]["available"]
    r = await client.get(f"/api/v1/files/{file_id}/content", headers=ines)
    assert r.status_code == 200
    # Iets van een ander delen kan niet (alleen je eigen bestanden)
    r = await client.post(f"{API}/{gid}/berichten", json={"node_id": file_id}, headers=ines)
    assert r.status_code in (403, 404)

    # De map Gesprekken (voor een bestand van je toestel): steeds dezelfde
    a = (await client.get(f"{API}/map", headers=ines)).json()["id"]
    b = (await client.get(f"{API}/map", headers=ines)).json()["id"]
    assert a == b

    # Weggaan en eruit zetten
    assert (await client.delete(f"{API}/{gid}/leden/{annick_id}", headers=ines)).status_code == 403
    assert (await client.delete(f"{API}/{gid}/leden/{annick_id}", headers=jonas)).status_code == 204
    assert (await client.get(f"{API}/{gid}", headers=annick)).status_code == 404
    jonas_id = await me(client, jonas)
    assert (await client.delete(f"{API}/{gid}/leden/{jonas_id}", headers=jonas)).status_code == 204
    # Er is altijd een beheerder
    room = (await client.get(f"{API}/{gid}", headers=ines)).json()
    assert any(m["role"] == "admin" for m in room["members"])

    # Een 1-op-1 verlaat je niet
    direct = (await client.post(API, json={"user_ids": [ines_id]}, headers=jarno)).json()
    r = await client.delete(f"{API}/{direct['id']}/leden/{jarno_id}", headers=jarno)
    assert r.status_code == 422


async def test_bellen(client, admin, settings, rt):
    jonas, _ = admin
    ines = await new_user(client, jonas, "ines@example.nl")
    jonas_id, ines_id = await me(client, jonas), await me(client, ines)
    rid = (await client.post(API, json={"user_ids": [ines_id]}, headers=jonas)).json()["id"]

    live = Listen(ines_id)
    try:
        r = await client.post(f"{API}/{rid}/oproep", json={"media": "video"}, headers=jonas)
        assert r.status_code == 201, r.text
        assert r.json()["participants"] == []
        [ring] = live.take("call.ring")
        assert ring["data"]["media"] == "video" and ring["data"]["from"]["display_name"] == "Jonas"
        call_id = ring["data"]["call_id"]
        assert [c["id"] for c in (await client.get(f"{API}/oproepen", headers=ines)).json()] == [
            call_id
        ]
        # De melding gaat over (ook als Ines verbonden is: haar telefoon moet overgaan)
        async with maker(settings)() as s:
            [n] = (await s.scalars(select(Notification).where(Notification.kind == "call"))).all()
            assert n.params["media"] == "video" and not n.params["missed"]

        r = await client.post(f"{API}/{rid}/oproep/opnemen", headers=ines)
        assert r.json()["participants"] == [jonas_id]
        # Signalen alleen tussen deelnemers
        sig = {"to": jonas_id, "kind": "offer", "data": {"sdp": "v=0"}}
        live_jonas = Listen(jonas_id)
        try:
            assert (
                await client.post(f"{API}/{rid}/oproep/signaal", json=sig, headers=ines)
            ).status_code == 204
            [got] = live_jonas.take("call.signal")
            assert got["data"]["from"] == ines_id and got["data"]["data"] == {"sdp": "v=0"}
        finally:
            live_jonas.close()
        outsider = await new_user(client, jonas, "jarno@example.nl")
        r = await client.post(f"{API}/{rid}/oproep/signaal", json=sig, headers=outsider)
        assert r.status_code == 409
        assert (await client.post(f"{API}/{rid}/oproep/hartslag", headers=ines)).status_code == 204

        await asyncio.sleep(0.01)
        assert (await client.post(f"{API}/{rid}/oproep/ophangen", headers=ines)).status_code == 204
        [ended] = live.take("call.ended")
        assert ended["data"]["call_id"] == call_id
    finally:
        live.close()
    assert rid not in {str(k) for k in calls_mod.calls}
    msgs = (await client.get(f"{API}/{rid}/berichten", headers=ines)).json()
    assert msgs[-1]["kind"] == "call" and msgs[-1]["meta"]["missed"] is False

    # Niemand neemt op: na RING_S gemist, met een melding "gemist"
    await client.post(f"{API}/{rid}/oproep", json={"media": "audio"}, headers=jonas)
    call = calls_mod.calls[uuid.UUID(rid)]
    call.ring_until = time.monotonic() - 1
    async with maker(settings)() as s:
        await calls_mod.sweep(s.bind)
    assert uuid.UUID(rid) not in calls_mod.calls
    msgs = (await client.get(f"{API}/{rid}/berichten", headers=ines)).json()
    assert msgs[-1]["kind"] == "call" and msgs[-1]["meta"]["missed"] is True
    async with maker(settings)() as s:
        missed = (await s.scalars(select(Notification).where(Notification.kind == "call"))).all()
        assert any(n.params.get("missed") for n in missed)

    # Weigeren in een 1-op-1 beëindigt de oproep
    await client.post(f"{API}/{rid}/oproep", json={"media": "audio"}, headers=jonas)
    assert (await client.post(f"{API}/{rid}/oproep/weigeren", headers=ines)).status_code == 204
    assert uuid.UUID(rid) not in calls_mod.calls

    # Wegvallen zonder hartslag
    await client.post(f"{API}/{rid}/oproep", json={"media": "audio"}, headers=jonas)
    await client.post(f"{API}/{rid}/oproep/opnemen", headers=ines)
    call = calls_mod.calls[uuid.UUID(rid)]
    for user in list(call.joined):
        call.joined[user] = time.monotonic() - calls_mod.GONE_S - 1
    async with maker(settings)() as s:
        await calls_mod.sweep(s.bind)
    assert uuid.UUID(rid) not in calls_mod.calls
    async with maker(settings)() as s:
        count = len((await s.scalars(select(ChatMessage).where(ChatMessage.kind == "call"))).all())
    assert count == 4


async def test_gasten_en_uit(client, admin, settings, rt):
    jonas, _ = admin
    r = await client.get(API, headers=jonas)
    assert r.status_code == 200
    r = await client.get(f"{API}/ice", headers=jonas)
    assert r.json() == {"ice_servers": []}
    async with maker(settings)() as session:
        await plugins.store(session, "gesprekken", enabled=False)
    await rt.refresh()
    assert (await client.get(API, headers=jonas)).status_code == 404
