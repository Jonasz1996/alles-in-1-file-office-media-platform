"""activiteit: wie wat deed met mappen en bestanden (BACKLOG punt 32)

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-01 00:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: activity (app.models.Activity). Niets bestaands
verandert; de downgrade haalt de tabel weg (alleen de geschiedenis van Activiteit gaat verloren,
de bestanden niet).

Keten: ... -> 0030 (passkeys) -> 0031 (favorieten) -> 0032 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0032"
down_revision = "0031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "actor_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("node_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("place", sa.String(255), nullable=True),
        sa.Column("mpath", sa.Text(), nullable=False),
        sa.Column("detail", sa.String(255), nullable=True),
    )
    op.create_index("ix_activity_owner_at", "activity", ["owner_id", "at"])
    op.create_index("ix_activity_at", "activity", ["at"])


def downgrade() -> None:
    op.drop_index("ix_activity_at", table_name="activity")
    op.drop_index("ix_activity_owner_at", table_name="activity")
    op.drop_table("activity")
