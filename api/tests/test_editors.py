"""De editors in de browser (/editors/<soort>/, app/main.py): een statische site met een eigen
CSP, alleen in een frame van onszelf; zonder editor 404 editor_missing."""

import pytest

pytestmark = pytest.mark.anyio


async def test_zonder_editor(client):
    r = await client.get("/editors/video/")
    assert r.status_code == 404 and r.json()["detail"]["code"] == "editor_missing"


async def test_de_video_editor(client, settings, tmp_path, monkeypatch):
    site = tmp_path / "editors" / "video"
    site.mkdir(parents=True)
    (site / "index.html").write_text("<!doctype html><script>1</script>")
    (site / "app_bg.wasm").write_bytes(b"\0asm\1\0\0\0")
    (site / "app.js").write_text("export default 1")
    (tmp_path / "geheim.txt").write_text("nee")
    monkeypatch.setattr(settings, "editors_dir", tmp_path / "editors")

    r = await client.get("/editors/video/")
    assert r.status_code == 200 and r.text.startswith("<!doctype html>")
    csp = r.headers["content-security-policy"]
    assert "'wasm-unsafe-eval'" in csp and "frame-ancestors 'self'" in csp
    assert r.headers["cache-control"] == "no-cache"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"

    r = await client.get("/editors/video/app_bg.wasm?v=abc")
    assert r.headers["content-type"] == "application/wasm"
    assert "immutable" in r.headers["cache-control"]
    r = await client.get("/editors/video/app.js")
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache"  # zonder ?v= niet voor altijd

    # Tekenen: de hash van de build zit in de naam
    vector = tmp_path / "editors" / "vector"
    vector.mkdir()
    (vector / "index.html").write_text("<!doctype html>")
    (vector / "app-4fcc8b2396f911d4_bg.wasm").write_bytes(b"\0asm")
    r = await client.get("/editors/vector/app-4fcc8b2396f911d4_bg.wasm")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]

    for bad in ("/editors/video/../../geheim.txt", "/editors/video/nope.js", "/editors/foto/"):
        assert (await client.get(bad)).status_code == 404, bad
    # De web-app geeft geen index.html voor een pad onder /editors/
    assert (await client.get("/editors")).status_code == 404
