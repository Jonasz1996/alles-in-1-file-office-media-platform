"""opmerkingen: een gesprekje onder een map of bestand (BACKLOG punt 33)

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-01 01:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: comment (app.models.Comment). Niets bestaands
verandert; de downgrade haalt de tabel weg (de opmerkingen gaan verloren, de bestanden niet).

Keten: ... -> 0031 (favorieten) -> 0032 (activiteit) -> 0033 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "comment",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "author_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
    )
    op.create_index("ix_comment_node_at", "comment", ["node_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_comment_node_at", table_name="comment")
    op.drop_table("comment")
