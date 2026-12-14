"""web_watch en web_snapshot: websites volgen (plugin websites, vervangt changedetection.io)

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-07 12:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: per gebruiker de websites die hij volgt
(web_watch) en de tekst van elke versie die anders was (web_snapshot). Weg met de gebruiker en met
de website (ON DELETE CASCADE). Niets aan bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0044 (virus-result) -> 0045 (ntfy-message) -> 0046 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0046"
down_revision = "0045"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "web_watch",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("tag", sa.String(100), nullable=False),
        sa.Column("interval_min", sa.Integer(), nullable=False),
        sa.Column("filter", sa.String(1000), nullable=False),
        sa.Column("ignore", sa.Text(), nullable=False),
        sa.Column("notify", sa.Boolean(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_check_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_web_watch_user", "web_watch", ["user_id"])
    op.create_index("ix_web_watch_next", "web_watch", ["next_check_at"])
    op.create_table(
        "web_snapshot",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "watch_id",
            sa.Uuid(),
            sa.ForeignKey("web_watch.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
    )
    op.create_index("ix_web_snapshot_watch_at", "web_snapshot", ["watch_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_web_snapshot_watch_at", table_name="web_snapshot")
    op.drop_table("web_snapshot")
    op.drop_index("ix_web_watch_next", table_name="web_watch")
    op.drop_index("ix_web_watch_user", table_name="web_watch")
    op.drop_table("web_watch")
