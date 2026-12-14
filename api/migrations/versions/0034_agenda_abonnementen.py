"""agenda-abonnementen: een iCal-adres als agenda die alleen leest (BACKLOG punt 34)

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-01 02:00:00.000000

Drie kolommen erbij in dav_collection, op SQLite en PostgreSQL gelijk: source_url (het adres;
leeg = een gewone agenda), refreshed_at en refresh_error (app.subscriptions). Niets bestaands
verandert. De downgrade haalt de kolommen weg: een abonnement wordt dan een gewone agenda met
de laatst opgehaalde afspraken (niets gaat verloren).

Keten: ... -> 0032 (activiteit) -> 0033 (opmerkingen) -> 0034 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0034"
down_revision = "0033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Gewoon ADD COLUMN, geen batch: die bouwt dav_collection op SQLite opnieuw op, en
    # dav_object hangt er met ON DELETE CASCADE aan
    op.add_column("dav_collection", sa.Column("source_url", sa.String(2000), nullable=True))
    op.add_column(
        "dav_collection", sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("dav_collection", sa.Column("refresh_error", sa.String(300), nullable=True))


def downgrade() -> None:
    # DROP COLUMN (SQLite 3.35+): ook hier geen batch
    op.drop_column("dav_collection", "refresh_error")
    op.drop_column("dav_collection", "refreshed_at")
    op.drop_column("dav_collection", "source_url")
