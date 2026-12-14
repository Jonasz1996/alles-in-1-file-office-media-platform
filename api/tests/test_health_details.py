"""/health/details en /metrics (ClusterForge, Zabbix): alleen met het token uit de .env."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.anyio

TOKEN = {"Authorization": "Bearer test-gezondheid"}


async def test_zonder_token_in_de_env_bestaan_ze_niet(client, settings):
    settings.health_token = ""
    assert (await client.get("/health/details", headers=TOKEN)).status_code == 404
    assert (await client.get("/metrics", headers=TOKEN)).status_code == 404


async def test_details_en_metrics(client, settings, admin):
    settings.health_token = "test-gezondheid"
    assert (await client.get("/health/details")).status_code == 401
    r = await client.get("/health/details", headers={"Authorization": "Bearer fout"})
    assert r.status_code == 401

    r = await client.get("/health/details", headers=TOKEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok" and body["node"] == settings.node_name
    db = body["checks"]["database"]
    assert db["state"] == "ok" and db["revision"] == db["head"] and db["latency_s"] >= 0
    assert body["checks"]["storage"]["state"] == "ok"
    assert body["checks"]["storage"]["free_bytes"] > 0
    assert body["checks"]["media_worker"] == {"state": "off"}

    r = await client.get("/metrics", headers=TOKEN)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    lines = {
        line.split(" ")[0]: line.split(" ")[1]
        for line in r.text.splitlines()
        if line and not line.startswith("#")
    }
    assert lines["platform_up"] == "1" and lines["platform_database_up"] == "1"
    assert lines["platform_database_migration_current"] == "1"
    assert lines["platform_users"] == "1" and lines["platform_media_worker_up"] == "0"
    assert any(k.startswith("platform_info{version=") for k in lines)


async def test_opslag_weg_is_down(client, settings, monkeypatch):
    settings.health_token = "test-gezondheid"
    from app.routers import health

    def kapot(settings):
        return health.Check("down", {"error": "OSError"})

    monkeypatch.setattr(health, "_storage", kapot)
    r = await client.get("/health/details", headers=TOKEN)
    assert r.status_code == 503 and r.json()["status"] == "down"
    r = await client.get("/metrics", headers=TOKEN)
    assert "platform_up 0" in r.text and "platform_storage_writable 0" in r.text


async def test_metrics_van_de_zware_tools(client, settings, monkeypatch):
    import uuid

    from fastapi import HTTPException

    from app import toolslots

    settings.health_token = "test-gezondheid"
    slots = toolslots.ToolSlots(total=3, per_user=1)
    monkeypatch.setattr(toolslots, "SLOTS", slots)
    eva = uuid.uuid4()
    async with slots.hold(eva, "pdf", "merge"):
        with pytest.raises(HTTPException):
            slots.check(eva)
        with pytest.raises(HTTPException):
            slots.check(eva, "pdf")
        r = await client.get("/metrics", headers=TOKEN)
    assert "platform_tools_running 1" in r.text
    assert "platform_tools_slots_total 3" in r.text
    assert "platform_tools_slots_per_user 1" in r.text
    # De duur per PDF-bewerking komt pas na het einde van de bewerking
    assert "platform_tools_pdf_op_seconds_count" not in r.text
    r = await client.get("/metrics", headers=TOKEN)
    assert 'platform_tools_pdf_op_seconds_count{op="merge"} 1' in r.text
    assert 'platform_tools_pdf_op_seconds_sum{op="merge"}' in r.text
    assert 'platform_tools_runs_total{kind="pdf"} 1' in r.text
    assert "platform_tools_refused_total 2" in r.text
    assert 'platform_tools_refused_by_kind_total{kind="pdf"} 1' in r.text
    assert 'platform_tools_refused_by_kind_total{kind="other"} 1' in r.text
    assert r.text.count("# TYPE platform_tools_runs_total counter") == 1


async def test_metrics_duur_van_de_tools(client, settings, monkeypatch):
    """platform_tools_seconds: een histogram per soort, cumulatief, met som en aantal."""
    from app import toolslots

    settings.health_token = "test-gezondheid"
    slots = toolslots.ToolSlots()
    monkeypatch.setattr(toolslots, "SLOTS", slots)
    slots.observe("pdf", 0.2)
    slots.observe("pdf", 7.0)
    slots.observe("pdf", 9999.0)
    r = await client.get("/metrics", headers=TOKEN)
    assert r.text.count("# TYPE platform_tools_seconds histogram") == 1
    assert 'platform_tools_seconds_bucket{kind="pdf",le="0.5"} 1' in r.text
    assert 'platform_tools_seconds_bucket{kind="pdf",le="5"} 1' in r.text
    assert 'platform_tools_seconds_bucket{kind="pdf",le="10"} 2' in r.text
    assert 'platform_tools_seconds_bucket{kind="pdf",le="600"} 2' in r.text
    assert 'platform_tools_seconds_bucket{kind="pdf",le="+Inf"} 3' in r.text
    assert 'platform_tools_seconds_sum{kind="pdf"} 10006.200' in r.text
    assert 'platform_tools_seconds_count{kind="pdf"} 3' in r.text


async def test_metrics_mislukte_tools(client, settings, monkeypatch, admin):
    """platform_tools_errors_total: een kapotte PDF telt bij soort pdf met zijn foutcode; een
    fout buiten hold() bij other."""
    from app import toolslots

    settings.health_token = "test-gezondheid"
    from app.routers import pdf_tools

    slots = toolslots.ToolSlots()
    monkeypatch.setattr(toolslots, "SLOTS", slots)
    monkeypatch.setattr(pdf_tools, "SLOTS", slots)
    jonas, _ = admin
    r = await client.post(
        "/api/v1/tools/pdf/pages",
        files={"files": ("kapot.pdf", b"%PDF-1.4 dit is geen pdf", "application/pdf")},
        headers=jonas,
    )
    assert r.status_code == 422, r.text
    slots.fail("crash")
    r = await client.get("/metrics", headers=TOKEN)
    assert r.text.count("# TYPE platform_tools_errors_total counter") == 1
    assert 'platform_tools_errors_total{kind="pdf",code="pdf_unreadable"} 1' in r.text
    assert 'platform_tools_errors_total{kind="other",code="crash"} 1' in r.text


async def test_metrics_vertalen(client, settings, monkeypatch):
    """Vertalen in /metrics (backlog-tools punt 118): per soort, en fouten per code."""
    from app.translate import engine

    settings.health_token = "test-gezondheid"
    stats = engine.Stats()
    monkeypatch.setattr(engine, "STATS", stats)
    stats.ok("text", 120)
    stats.ok("text", 30)
    stats.ok("file", 900)
    stats.fail("file", "translate_unreachable")
    r = await client.get("/metrics", headers=TOKEN)
    assert 'platform_tools_translate_total{kind="text"} 2' in r.text
    assert 'platform_tools_translate_chars_total{kind="text"} 150' in r.text
    assert 'platform_tools_translate_chars_total{kind="file"} 900' in r.text
    assert (
        'platform_tools_translate_errors_total{kind="file",code="translate_unreachable"} 1'
        in r.text
    )


async def test_metrics_omzetten_per_formaat(client, settings, monkeypatch):
    """Omzetten per doelformaat in /metrics (backlog-tools punt 137)."""
    from app.routers import convert_tools

    settings.health_token = "test-gezondheid"
    monkeypatch.setattr(convert_tools, "FORMATS_DONE", {"webp": 3, "jpg": 1})
    r = await client.get("/metrics", headers=TOKEN)
    assert 'platform_tools_convert_total{format="webp"} 3' in r.text
    assert 'platform_tools_convert_total{format="jpg"} 1' in r.text
