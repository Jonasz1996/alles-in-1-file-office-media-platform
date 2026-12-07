"""dav_collection.refresh_minutes: verversinterval per agenda-abonnement (plugin agenda)

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-07 12:00:00.000000

Eén kolom erbij, op SQLite en PostgreSQL gelijk: hoe vaak een abonnement (een iCal-adres, of de
afvalkalender van plugin afvalkalender) ververst wordt, in minuten. Leeg = het oude gedrag (elk
uur). Niets gaat verloren; de downgrade haalt de kolom weg.

Keten: ... -> 0045 (ntfy-message) -> 0046 (web-watch) -> 0047 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0047"
down_revision = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("dav_collection") as batch:
        batch.add_column(sa.Column("refresh_minutes", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("dav_collection") as batch:
        batch.drop_column("refresh_minutes")
