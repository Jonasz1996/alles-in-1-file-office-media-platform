"""login_guard: foute wachtwoorden op rij per account

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-30 19:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: login_guard (app.models.LoginGuard). Niets
bestaands verandert; de downgrade haalt de tabel weg (dan zijn alle tellers weer nul).

Keten: ... -> 0024 (Torrents) -> 0025 (Whisper) -> 0026 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "login_guard",
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("failures", sa.Integer(), nullable=False),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ip", sa.String(length=64), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("login_guard")
