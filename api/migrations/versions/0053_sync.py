"""sync_device, sync_folder, sync_file en sync_remote: Synchroniseren (plugin sync)

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-07 16:00:00.000000

Vier nieuwe tabellen, op SQLite en PostgreSQL gelijk (docs/synchroniseren.md). sync_device: de
Syncthing-apparaten van een gebruiker; sync_folder: een map in Bestanden die met apparaten
synchroniseert (map-ID uniek op het hele platform); sync_file: de index per map en per apparaat
(device "" = het platform zelf); sync_remote: het indexnummer van elk ander apparaat per map.
Weg met de gebruiker of de map (ON DELETE CASCADE); de map in Bestanden zelf blijft altijd
staan (node_id wordt NULL als die definitief weg is). Niets aan bestaande tabellen. De
downgrade haalt ze weg.

Keten: ... -> 0050 (gesprekken) -> 0051 (budget) -> 0052 (boodschappen) -> 0053 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def _user():
    return sa.Column(
        "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )


def _folder():
    return sa.Column(
        "folder_id",
        sa.Uuid(),
        sa.ForeignKey("sync_folder.id", ondelete="CASCADE"),
        primary_key=True,
    )


def upgrade() -> None:
    op.create_table(
        "sync_device",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("device_id", sa.String(63), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("addresses", sa.JSON(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("auto_accept", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_address", sa.String(300), nullable=True),
        sa.UniqueConstraint("user_id", "device_id", name="uq_sync_device_user"),
    )
    op.create_index("ix_sync_device_user_id", "sync_device", ["user_id"])
    op.create_index("ix_sync_device_device_id", "sync_device", ["device_id"])
    op.create_table(
        "sync_folder",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("folder_id", sa.String(64), nullable=False, unique=True),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("type", sa.String(12), nullable=False),
        sa.Column("devices", sa.JSON(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rescan_s", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("ignore_delete", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ignore", sa.Text(), nullable=False, server_default=""),
        sa.Column("max_conflicts", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("order", sa.String(16), nullable=False, server_default="random"),
        sa.Column("index_id", sa.BigInteger(), nullable=False),
        sa.Column("requested", sa.String(16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sync_folder_user_id", "sync_folder", ["user_id"])
    op.create_table(
        "sync_file",
        _folder(),
        sa.Column("device", sa.String(63), primary_key=True),
        sa.Column("key", sa.String(32), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", sa.Integer(), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("permissions", sa.Integer(), nullable=False),
        sa.Column("modified_s", sa.BigInteger(), nullable=False),
        sa.Column("modified_ns", sa.Integer(), nullable=False),
        sa.Column("modified_by", sa.BigInteger(), nullable=False),
        sa.Column("deleted", sa.Boolean(), nullable=False),
        sa.Column("invalid", sa.Boolean(), nullable=False),
        sa.Column("no_permissions", sa.Boolean(), nullable=False),
        sa.Column("version", sa.LargeBinary(), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("block_size", sa.Integer(), nullable=False),
        sa.Column("blocks", sa.LargeBinary(), nullable=False),
        sa.Column("blocks_hash", sa.LargeBinary(), nullable=False),
        sa.Column("symlink_target", sa.LargeBinary(), nullable=False),
        sa.Column("node_id", sa.Uuid(), nullable=True),
        sa.Column("blob", sa.String(64), nullable=True),
        sa.Column("local_changed", sa.Boolean(), nullable=False),
    )
    op.create_index("ix_sync_file_seq", "sync_file", ["folder_id", "device", "sequence"])
    op.create_index("ix_sync_file_blocks_hash", "sync_file", ["blocks_hash"])
    op.create_index("ix_sync_file_blob", "sync_file", ["blob"])
    op.create_table(
        "sync_remote",
        _folder(),
        sa.Column("device", sa.String(63), primary_key=True),
        sa.Column("index_id", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("sync_remote")
    op.drop_index("ix_sync_file_blob", table_name="sync_file")
    op.drop_index("ix_sync_file_blocks_hash", table_name="sync_file")
    op.drop_index("ix_sync_file_seq", table_name="sync_file")
    op.drop_table("sync_file")
    op.drop_index("ix_sync_folder_user_id", table_name="sync_folder")
    op.drop_table("sync_folder")
    op.drop_index("ix_sync_device_device_id", table_name="sync_device")
    op.drop_index("ix_sync_device_user_id", table_name="sync_device")
    op.drop_table("sync_device")
