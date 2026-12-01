"""inzichten: meetpunten en dashboards van de plugin Inzichten (app/insights)

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-01 09:30:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk:
- insight_sample: meetpunten van het systeem (per minuut en per uur, per node);
- insight_dashboard: eigen dashboards (naam, tegels, filters) per gebruiker.
Niets bestaands verandert. De tabellen blijven als de plugin uit staat (docs/plugins.md). De
downgrade haalt ze weg.

Keten: ... -> 0040 (nas-map) -> 0041 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "insight_sample",
        sa.Column("at", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("res", sa.String(1), primary_key=True),
        sa.Column("node", sa.String(64), primary_key=True),
        sa.Column("metric", sa.String(32), primary_key=True),
        sa.Column("value", sa.Float(), nullable=False),
    )
    op.create_table(
        "insight_dashboard",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("shared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("tiles", sa.JSON(), nullable=False),
        sa.Column("filters", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_insight_dashboard_owner_id", "insight_dashboard", ["owner_id"])


def downgrade() -> None:
    op.drop_index("ix_insight_dashboard_owner_id", table_name="insight_dashboard")
    op.drop_table("insight_dashboard")
    op.drop_table("insight_sample")
