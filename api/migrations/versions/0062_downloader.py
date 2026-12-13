"""dl_package, dl_item: Downloader (plugin downloader, vervangt pyLoad)

Revision ID: 0062
Revises: 0061
Create Date: 2026-12-13 18:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: pakketten (waar het naartoe gaat, scannen,
uitpakken) en hun links (soort, voortgang, stand). Niets aan bestaande tabellen. De downgrade
haalt ze weg.

Keten: ... -> 0060 (sport meer) -> 0061 (sport uitrusting) -> 0062 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0062"
down_revision = "0061"
branch_labels = None
depends_on = None


def _user() -> sa.Column:
    return sa.Column(
        "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "dl_package",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("target", sa.String(10), nullable=False),
        sa.Column("folder_id", sa.Uuid(), nullable=True),
        sa.Column("scan", sa.Boolean(), nullable=False),
        sa.Column("extract", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_dl_package_user", "dl_package", ["user_id"])
    op.create_table(
        "dl_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "package_id",
            sa.Uuid(),
            sa.ForeignKey("dl_package.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _user(),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(4000), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("done_bytes", sa.BigInteger(), nullable=False),
        sa.Column("speed", sa.Integer(), nullable=False),
        sa.Column("parts", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("virus", sa.String(200), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_try_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("node_id", sa.Uuid(), nullable=True),
        sa.Column("torrent_id", sa.Uuid(), nullable=True),
        sa.Column("path", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_dl_item_package", "dl_item", ["package_id"])
    op.create_index("ix_dl_item_state", "dl_item", ["state"])


def downgrade() -> None:
    op.drop_index("ix_dl_item_state", table_name="dl_item")
    op.drop_index("ix_dl_item_package", table_name="dl_item")
    op.drop_table("dl_item")
    op.drop_index("ix_dl_package_user", table_name="dl_package")
    op.drop_table("dl_package")
