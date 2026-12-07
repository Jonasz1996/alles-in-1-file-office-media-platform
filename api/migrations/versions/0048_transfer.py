"""transfer en transfer_log: overdrachten (plugin overdracht, de Gokapi-vervanger)

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-07 12:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: de overdrachten (downloadlinks met een
maximum aantal downloads, vervaldatum en wachtwoord, en ontvangstlinks) en hun log (openen,
downloaden, uploaden, met IP en user-agent). Weg met de gebruiker (ON DELETE CASCADE); de map en
de uploadlink erachter mogen weg (SET NULL). De downgrade haalt beide tabellen weg.

Keten: ... -> 0046 (web-watch) -> 0047 (agenda-verversen) -> 0048 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0048"
down_revision = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "transfer",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("token", sa.String(64), nullable=False, unique=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "folder_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column(
            "share_id", sa.Uuid(), sa.ForeignKey("share.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("password_hash", sa.String(255), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_downloads", sa.Integer(), nullable=True),
        sa.Column("downloads", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_files", sa.Integer(), nullable=True),
        sa.Column("max_bytes", sa.BigInteger(), nullable=True),
        sa.Column("delete_files", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notify", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_transfer_owner_id", "transfer", ["owner_id"])
    op.create_table(
        "transfer_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "transfer_id",
            sa.Uuid(),
            sa.ForeignKey("transfer.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event", sa.String(16), nullable=False),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("counted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ip", sa.String(45), nullable=False, server_default=""),
        sa.Column("user_agent", sa.String(500), nullable=False, server_default=""),
    )
    op.create_index("ix_transfer_log_transfer_at", "transfer_log", ["transfer_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_transfer_log_transfer_at", table_name="transfer_log")
    op.drop_table("transfer_log")
    op.drop_index("ix_transfer_owner_id", table_name="transfer")
    op.drop_table("transfer")
