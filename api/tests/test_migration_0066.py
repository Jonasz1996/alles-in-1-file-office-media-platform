"""Migratie 0066 (overdracht aanvullen, 13-12): de modellen van transfer, transfer_link en
transfer_log zijn precies wat de migratie maakt, en terug naar 0065 en weer omhoog werkt."""

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from app.db import get_engine
from app.models import Base
from tests.test_migration_0006 import migrate
from tests.test_migration_0007 import schema, settings_at

TABLES = ("transfer", "transfer_link", "transfer_log")


def _ours(change) -> bool:
    text = repr(change)
    return any(f"'{t}'" in text or f"table_name='{t}'" in text for t in TABLES)


@pytest.mark.anyio
async def test_modellen_gelijk_aan_de_migratie_en_terug(tmp_path):
    settings = settings_at(tmp_path, "db")
    await migrate(settings, command.upgrade, "head")

    def diff(connection):
        context = MigrationContext.configure(
            connection, opts={"compare_type": True, "compare_server_default": False}
        )
        return compare_metadata(context, Base.metadata)

    async with get_engine(settings).connect() as conn:
        changes = await conn.run_sync(diff)
    assert [c for c in changes if _ours(c)] == []

    def columns(tables, name):
        return {c[1] for c in tables[name]["columns"]}

    await migrate(settings, command.downgrade, "0065")
    tables = await schema(settings)
    assert "transfer_link" not in tables and "e2e" not in columns(tables, "transfer")
    await migrate(settings, command.upgrade, "head")
    tables = await schema(settings)
    assert "nas_login" in columns(tables, "transfer") and "via" in columns(tables, "transfer_log")
