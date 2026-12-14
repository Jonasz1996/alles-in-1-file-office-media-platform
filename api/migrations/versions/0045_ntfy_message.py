"""ntfy_message: berichten van ntfy-servers die een gebruiker volgt (plugin ntfy-client)

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-07 03:00:00.000000

Een nieuwe tabel, op SQLite en PostgreSQL gelijk: per gebruiker de berichten van zijn
abonnementen op ntfy-servers (de web-app als ntfy-app), met gelezen. Uniek per abonnement op de
id van de server. Weg met de gebruiker (ON DELETE CASCADE). De downgrade haalt de tabel weg.

Keten: ... -> 0043 (torrent-map) -> 0044 (virus-result) -> 0045 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0045"
down_revision = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ntfy_message",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("sub_id", sa.String(32), nullable=False),
        sa.Column("server_id", sa.String(64), nullable=False),
        sa.Column("topic", sa.String(128), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.String(500), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("click", sa.String(1000), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "sub_id", "server_id", name="uq_ntfy_message_server_id"),
    )
    op.create_index("ix_ntfy_message_user_at", "ntfy_message", ["user_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_ntfy_message_user_at", table_name="ntfy_message")
    op.drop_table("ntfy_message")
