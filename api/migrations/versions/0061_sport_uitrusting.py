"""sport_gear en sport_activity_gear: uitrusting van Sport met een kilometerteller

Revision ID: 0061
Revises: 0060
Create Date: 2026-12-13 19:30:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: de uitrusting per gebruiker (schoenen, een
fiets, ...) en welke uitrusting bij welke activiteit hoorde. Niets aan bestaande tabellen. De
downgrade haalt ze weg (de uitrusting en de koppelingen zijn dan weg; de activiteiten blijven).

Keten: ... -> 0059 (meldingen) -> 0060 (sport: FIT, zonder bestand) -> 0061 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0061"
down_revision = "0060"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sport_gear",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("start_distance", sa.Float(), server_default="0", nullable=False),
        sa.Column("alert_distance", sa.Float(), nullable=True),
        sa.Column("alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("default_sports", sa.JSON(), nullable=False),
        sa.Column("ext_id", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sport_gear_owner", "sport_gear", ["owner_id"])
    op.create_table(
        "sport_activity_gear",
        sa.Column(
            "activity_id",
            sa.Uuid(),
            sa.ForeignKey("sport_activity.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "gear_id",
            sa.Uuid(),
            sa.ForeignKey("sport_gear.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
    )
    op.create_index("ix_sport_activity_gear_gear", "sport_activity_gear", ["gear_id"])


def downgrade() -> None:
    op.drop_index("ix_sport_activity_gear_gear", table_name="sport_activity_gear")
    op.drop_table("sport_activity_gear")
    op.drop_index("ix_sport_gear_owner", table_name="sport_gear")
    op.drop_table("sport_gear")
