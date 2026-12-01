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

    from app.routers import pdf_tools

    settings.health_token = "test-gezondheid"
    slots = pdf_tools.ToolSlots()
    monkeypatch.setattr(pdf_tools, "SLOTS", slots)
    eva = uuid.uuid4()
    async with slots.hold(eva, "pdf"):
        with pytest.raises(HTTPException):
            slots.check(eva)
        r = await client.get("/metrics", headers=TOKEN)
    assert "platform_tools_running 1" in r.text
    assert 'platform_tools_runs_total{kind="pdf"} 1' in r.text
    assert "platform_tools_refused_total 1" in r.text
    assert r.text.count("# TYPE platform_tools_runs_total counter") == 1
