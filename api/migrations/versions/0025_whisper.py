"""whisper: de rij van automatische ondertitels (Whisper op de RTX 3060 Ti)

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-30 18:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: arr_whisper (app.models.ArrWhisper), de rij
van de ondertitelaar. Niets bestaands verandert; de downgrade haalt de tabel weg. De gemaakte
ondertitels zijn gewone bestanden en blijven.

Keten: ... -> 0023 (Nextcloud) -> 0024 (Torrents) -> 0025 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "arr_whisper",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("state", sa.String(length=10), nullable=False),
        sa.Column("task", sa.String(length=10), nullable=False),
        sa.Column("language", sa.String(length=8), nullable=False),
        sa.Column("detected", sa.String(length=8), nullable=True),
        sa.Column("chunks_done", sa.Integer(), nullable=False),
        sa.Column("chunks_total", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column(
            "result_node_id",
            sa.Uuid(),
            sa.ForeignKey("node.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("auto", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('queued', 'running', 'done', 'failed', 'cancelled')",
            name="ck_arr_whisper_state",
        ),
        sa.CheckConstraint("task IN ('transcribe', 'translate')", name="ck_arr_whisper_task"),
    )
    op.create_index("ix_arr_whisper_node_id", "arr_whisper", ["node_id"])


def downgrade() -> None:
    op.drop_index("ix_arr_whisper_node_id", table_name="arr_whisper")
    op.drop_table("arr_whisper")
