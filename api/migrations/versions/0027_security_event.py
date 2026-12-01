"""security_event: het beveiligingslog

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-30 20:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: security_event (app.models.SecurityEvent).
Niets bestaands verandert; de downgrade haalt de tabel weg (en daarmee het log).

Keten: ... -> 0025 (Whisper) -> 0026 (teller foute wachtwoorden) -> 0027 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "security_event",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("detail", sa.String(length=300), nullable=True),
    )
    op.create_index("ix_security_event_at", "security_event", ["at"])
    op.create_index("ix_security_event_user_id", "security_event", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_security_event_user_id", table_name="security_event")
    op.drop_index("ix_security_event_at", table_name="security_event")
    op.drop_table("security_event")
