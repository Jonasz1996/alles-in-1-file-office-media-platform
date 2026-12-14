"""nas-map: een bibliotheek waarvan de bestanden op de NAS staan, met één kopie (app/nassync.py)

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-01 07:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk:
- nas_map: per bibliotheek (media_library) de map op de NAS, aan of uit, en hoe de laatste
  ronde ging (met held/confirm zoals nas_user);
- nas_map_entry: per pad wat er na de vorige ronde aan beide kanten hetzelfde was.
Een bibliotheek zonder rij in nas_map blijft gewoon in de blob-opslag. Niets bestaands
verandert. De downgrade haalt de tabellen weg; de bestanden op de NAS blijven staan.

Keten: ... -> 0038 (upscale-foto's) -> 0039 (nas-sync) -> 0040 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0040"
down_revision = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nas_map",
        sa.Column(
            "library_id",
            sa.Uuid(),
            sa.ForeignKey("media_library.id", ondelete="CASCADE"),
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
        sa.UniqueConstraint("folder", name="uq_nas_map_folder"),
    )
    op.create_table(
        "nas_map_entry",
        sa.Column(
            "library_id",
            sa.Uuid(),
            sa.ForeignKey("media_library.id", ondelete="CASCADE"),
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
    op.drop_table("nas_map_entry")
    op.drop_table("nas_map")
