"""nas-sync: gewone bestanden in twee richtingen met een map op de NAS (app/nassync.py)

Revision ID: 0039
Revises: 0038
Create Date: 2026-12-01 04:30:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk:
- nas_user: per gebruiker de map op de NAS, aan of uit, en hoe de laatste ronde ging (met
  held/confirm voor de veiligheidsstop bij veel verwijderingen);
- nas_entry: per pad wat er na de vorige ronde aan beide kanten hetzelfde was.
Niets bestaands verandert. De downgrade haalt ze weg; de bestanden op de NAS blijven staan.

Keten: ... -> 0037 (abonnementen zuinig) -> 0038 (upscale-foto's) -> 0039 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0039"
down_revision = "0038"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nas_user",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("folder", sa.String(255), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("held", sa.Text(), nullable=True),
        sa.Column("confirm", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("stats", sa.JSON(), nullable=True),
    )
    op.create_table(
        "nas_entry",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("path", sa.Text(), primary_key=True),
        sa.Column("kind", sa.String(4), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("mtime_ns", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("node_id", sa.Uuid(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("nas_entry")
    op.drop_table("nas_user")
