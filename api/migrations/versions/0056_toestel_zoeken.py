"""find_device, find_location, find_command: Toestel zoeken (plugin toestel-zoeken)

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-07 21:00:00.000000

Drie nieuwe tabellen, op SQLite en PostgreSQL gelijk: de toestellen van een gebruiker (met de
sha256 van hun eigen sleutel), de plekken die ze meldden en de opdrachten aan een toestel
(laten rinkelen, stoppen, nu zoeken). Niets aan bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0054 (webscraper) -> 0055 (opnsense) -> 0056 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "find_device",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("install_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("os", sa.String(40), nullable=False),
        sa.Column("app_version", sa.String(20), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("battery", sa.Integer(), nullable=True),
        sa.Column("charging", sa.Boolean(), nullable=True),
        sa.Column("network", sa.String(20), nullable=False),
        sa.Column("interval_min", sa.Integer(), nullable=True),
        sa.Column("direct", sa.Boolean(), nullable=False),
        sa.Column("problem", sa.String(40), nullable=False),
        sa.UniqueConstraint("user_id", "install_id", name="uq_find_device_install"),
        sa.UniqueConstraint("token_hash", name="uq_find_device_token"),
    )
    op.create_index("ix_find_device_user_id", "find_device", ["user_id"])
    op.create_table(
        "find_location",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "device_id",
            sa.Uuid(),
            sa.ForeignKey("find_device.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lon", sa.Float(), nullable=False),
        sa.Column("accuracy", sa.Float(), nullable=True),
        sa.Column("altitude", sa.Float(), nullable=True),
        sa.Column("speed", sa.Float(), nullable=True),
        sa.Column("bearing", sa.Float(), nullable=True),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("battery", sa.Integer(), nullable=True),
        sa.Column("reason", sa.String(10), nullable=False),
    )
    op.create_index("ix_find_location_device_at", "find_location", ["device_id", "at"])
    op.create_table(
        "find_command",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "device_id",
            sa.Uuid(),
            sa.ForeignKey("find_device.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("message", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detail", sa.String(300), nullable=False),
    )
    op.create_index("ix_find_command_device_status", "find_command", ["device_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_find_command_device_status", table_name="find_command")
    op.drop_table("find_command")
    op.drop_index("ix_find_location_device_at", table_name="find_location")
    op.drop_table("find_location")
    op.drop_index("ix_find_device_user_id", table_name="find_device")
    op.drop_table("find_device")
