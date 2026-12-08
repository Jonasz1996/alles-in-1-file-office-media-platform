"""melding_*: Meldingscentrum (plugin meldingen, centraal meldingsysteem 8/12)

Revision ID: 0059
Revises: 0058
Create Date: 2026-12-08 07:30:00.000000

Vier nieuwe tabellen, op SQLite en PostgreSQL gelijk: problemen (gebundeld op probleem-ID per
kanaal), hun ntfy-berichten, gelezen per gebruiker en probleem, en "alles gelezen" per
gebruiker. Niets aan bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0057 (toestel zoeken) -> 0058 (workouts) -> 0059 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0059"
down_revision = "0058"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "melding_probleem",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kanaal", sa.String(64), nullable=False),
        sa.Column("sleutel", sa.String(200), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("click", sa.String(1000), nullable=True),
        sa.Column("first_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("open", sa.Boolean(), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("kanaal", "sleutel", name="uq_melding_probleem_sleutel"),
    )
    op.create_index("ix_melding_probleem_last_at", "melding_probleem", ["last_at"])
    op.create_table(
        "melding_bericht",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "probleem_id",
            sa.Uuid(),
            sa.ForeignKey("melding_probleem.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kanaal", sa.String(64), nullable=False),
        sa.Column("ntfy_id", sa.String(64), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("opgelost", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("kanaal", "ntfy_id", name="uq_melding_bericht_ntfy_id"),
    )
    op.create_index("ix_melding_bericht_probleem_id", "melding_bericht", ["probleem_id"])
    op.create_table(
        "melding_gelezen",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "probleem_id",
            sa.Uuid(),
            sa.ForeignKey("melding_probleem.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_table(
        "melding_lezer",
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("alles_gelezen_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("melding_lezer")
    op.drop_table("melding_gelezen")
    op.drop_index("ix_melding_bericht_probleem_id", table_name="melding_bericht")
    op.drop_table("melding_bericht")
    op.drop_index("ix_melding_probleem_last_at", table_name="melding_probleem")
    op.drop_table("melding_probleem")
