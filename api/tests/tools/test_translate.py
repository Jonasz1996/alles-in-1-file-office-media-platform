"""Vertalen: de vorm van bestanden blijft, en de routes met een nep-LibreTranslate."""

from __future__ import annotations

import httpx
import pytest

from app.translate import engine, files

pytestmark = pytest.mark.anyio

SRT = """1
00:00:01,000 --> 00:00:02,000
Hallo wereld
tweede regel

2
00:00:03,000 --> 00:00:04,000
Tot ziens
"""


def test_srt_vorm():
    parts, template = files.segments("srt", SRT)
    assert parts == ["Hallo wereld\ntweede regel", "Tot ziens"]
    assert files.rebuild(template, [p.upper() for p in parts]) == SRT.replace(
        "Hallo wereld\ntweede regel", "HALLO WERELD\nTWEEDE REGEL"
    ).replace("Tot ziens", "TOT ZIENS")


def test_md_codeblok_blijft():
    text = "# Titel\n\nEen zin.\n\n```\ncode hier\n```\n"
    parts, template = files.segments("md", text)
    assert parts == ["# Titel", "Een zin."]
    assert "code hier" in files.rebuild(template, parts)


def fake(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/languages":
        return httpx.Response(200, json=[{"code": "nl", "name": "Dutch", "targets": ["en"]}])
    import json

    body = json.loads(request.content)
    return httpx.Response(
        200,
        json={
            "translatedText": [f"[{body['target']}]{q}" for q in body["q"]],
            "detectedLanguage": [{"language": "nl", "confidence": 90}],
        },
    )


async def test_motor_batches():
    client = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    lib = engine.Libre(engine.Conf(url="http://lt", key=None), client)
    out, detected = await lib.translate(["a" * 3000, "b" * 3000, "c"], "auto", "en")
    assert [o[:5] for o in out] == ["[en]a", "[en]b", "[en]c"] and detected == "nl"
    await client.aclose()


async def test_routes(client, admin, monkeypatch):
    jonas, _ = admin
    monkeypatch.setattr(engine, "STATS", engine.Stats())
    r = await client.get("/api/v1/tools/translate/config", headers=jonas)
    assert r.json()["configured"] is False
    r = await client.post(
        "/api/v1/tools/translate", json={"text": "hallo", "target": "en"}, headers=jonas
    )
    assert r.status_code == 503 and r.json()["detail"]["code"] == "translate_off"

    real = engine.Libre.__init__

    def init(self, conf, client=None):
        real(self, conf, httpx.AsyncClient(transport=httpx.MockTransport(fake)))

    monkeypatch.setattr(engine.Libre, "__init__", init)
    r = await client.put(
        "/api/v1/tools/translate/config", json={"url": "http://lt:5000"}, headers=jonas
    )
    assert r.status_code == 200, r.text
    assert r.json()["languages"][0]["code"] == "nl"

    r = await client.post(
        "/api/v1/tools/translate",
        json={"text": "hallo\n\nwereld", "target": "en"},
        headers=jonas,
    )
    assert r.json() == {"text": "[en]hallo\n\n[en]wereld", "detected": "nl"}
    # Tellers voor /metrics (punt 118): de fout van daarnet en nu de tekens van twee alinea's
    assert engine.STATS.failed == {("text", "translate_off"): 1}
    assert engine.STATS.requests == {"text": 1} and engine.STATS.chars == {"text": 11}

    r = await client.post(
        "/api/v1/tools/translate/file",
        files={"file": ("film.srt", SRT.encode(), "text/plain")},
        data={"target": "en"},
        headers=jonas,
    )
    assert r.status_code == 200
    assert "[en]Tot ziens" in r.text and "00:00:03,000 --> 00:00:04,000" in r.text
    assert "film.en.srt" in r.headers["content-disposition"]

    from tests.test_files import put, root

    home = (await root(client, jonas))["folder"]["id"]
    node = (await put(client, jonas, home, "notities.txt", b"hallo")).json()
    r = await client.post(
        "/api/v1/tools/translate/file",
        data={"id": node["id"], "target": "en", "save": "true"},
        headers=jonas,
    )
    assert r.status_code == 201, r.text
    assert r.json()["name"] == "notities.en.txt"
