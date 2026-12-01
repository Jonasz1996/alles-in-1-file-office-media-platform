"""favorieten: een ster bij eigen mappen en bestanden (BACKLOG punt 25)

Revision ID: 0031
Revises: 0030
Create Date: 2026-11-30 23:30:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: favorite (app.models.Favorite). Niets bestaands
verandert; de downgrade haalt de tabel weg (alleen de sterren gaan verloren, de bestanden niet).

Keten: ... -> 0029 (meldingen) -> 0030 (passkeys) -> 0031 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "favorite",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "node_id",
            sa.Uuid(),
            sa.ForeignKey("node.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_favorite_node_id", "favorite", ["node_id"])


def downgrade() -> None:
    op.drop_index("ix_favorite_node_id", table_name="favorite")
    op.drop_table("favorite")
