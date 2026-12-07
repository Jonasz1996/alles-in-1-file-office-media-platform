"""chat_room, chat_member en chat_message: Gesprekken (plugin gesprekken)

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-07 14:00:00.000000

Drie nieuwe tabellen, op SQLite en PostgreSQL gelijk. Een gesprek (1-op-1 of een groep), wie
erin zit (met tot waar hij las en wat zijn toestel al ontving: de gelezen-status) en de
berichten (tekst, een gedeeld bestand, een oproep of een systeemregel). Een bericht krijgt een
oplopend nummer, zodat "gelezen tot" één getal is. Weg met het gesprek (ON DELETE CASCADE); een
weggehaalde gebruiker laat zijn berichten staan (user_id NULL). Niets aan bestaande tabellen. De
downgrade haalt ze weg.

Keten: ... -> 0048 (transfer) -> 0049 (thuis) -> 0050 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0050"
down_revision = "0049"
branch_labels = None
depends_on = None

BIGINT_PG = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "chat_room",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("title", sa.String(120), nullable=False, server_default=""),
        # 1-op-1: de twee gebruikers-ids gesorteerd, zodat er per paar maar één gesprek is
        sa.Column("direct_key", sa.String(80), nullable=True, unique=True),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "chat_member",
        sa.Column(
            "room_id",
            sa.Uuid(),
            sa.ForeignKey("chat_room.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("role", sa.String(8), nullable=False, server_default="member"),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_id", BIGINT_PG, nullable=False, server_default="0"),
        sa.Column("delivered_id", BIGINT_PG, nullable=False, server_default="0"),
        sa.Column("muted", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_chat_member_user", "chat_member", ["user_id"])
    op.create_table(
        "chat_message",
        sa.Column("id", BIGINT_PG, primary_key=True, autoincrement=True, nullable=False),
        sa.Column(
            "room_id", sa.Uuid(), sa.ForeignKey("chat_room.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("meta", sa.JSON(), nullable=False),
        sa.Column("reply_to", BIGINT_PG, nullable=True),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_chat_message_room_id", "chat_message", ["room_id", "id"])


def downgrade() -> None:
    op.drop_index("ix_chat_message_room_id", table_name="chat_message")
    op.drop_table("chat_message")
    op.drop_index("ix_chat_member_user", table_name="chat_member")
    op.drop_table("chat_member")
    op.drop_table("chat_room")
