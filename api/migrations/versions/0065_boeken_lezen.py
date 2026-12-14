"""Mijn boeken: per gebruiker wat hij leest, met sterren, data en zijn plek (plugin boeken)

Revision ID: 0065
Revises: 0064
Create Date: 2026-12-14 00:30:00.000000

Deel 2 van Readarr uitzetten (Jonas 13-12, docs/boeken.md "Mijn boeken"). Eén nieuwe tabel,
book_read: per gebruiker en boek de status (wil lezen, aan het lezen, gelezen, gestopt), de
sterren, wanneer hij begon en klaar was, hoe ver hij is (percent) en zijn plek in het e-book
(place). Een boek of gebruiker weg = de rij weg. De downgrade haalt de tabel weg, met alles wat
erin staat.

Keten: ... -> 0063 (workouts: meer) -> 0064 (voeding) -> 0065 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0065"
down_revision = "0064"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "book_read",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "book_id", sa.Uuid(), sa.ForeignKey("book.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("stars", sa.Integer(), nullable=True),
        sa.Column("started_on", sa.Date(), nullable=True),
        sa.Column("finished_on", sa.Date(), nullable=True),
        sa.Column("percent", sa.Float(), nullable=False, server_default="0"),
        sa.Column("place", sa.JSON(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_book_read_user_status", "book_read", ["user_id", "status"])
    op.create_index("ix_book_read_book_id", "book_read", ["book_id"])


def downgrade() -> None:
    op.drop_index("ix_book_read_book_id", table_name="book_read")
    op.drop_index("ix_book_read_user_status", table_name="book_read")
    op.drop_table("book_read")
