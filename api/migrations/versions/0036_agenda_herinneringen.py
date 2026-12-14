"""agenda-herinneringen: een melding voor een afspraak begint (BACKLOG punt 37)

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-01 04:00:00.000000

Eén kolom en één index erbij in dav_object, op SQLite en PostgreSQL gelijk: reminded_for (het
begin waarvoor de herinnering al ging; verschuift de afspraak, dan komt er een nieuwe) en
ix_dav_object_starts op starts_at (app.reminders zoekt elke minuut wat er binnenkort begint).
Niets bestaands verandert; de downgrade haalt beide weg.

Keten: ... -> 0034 (abonnementen) -> 0035 (agenda's delen) -> 0036 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0036"
down_revision = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Gewoon ADD COLUMN, geen batch (zie 0034)
    op.add_column(
        "dav_object", sa.Column("reminded_for", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index("ix_dav_object_starts", "dav_object", ["starts_at"])


def downgrade() -> None:
    op.drop_index("ix_dav_object_starts", table_name="dav_object")
    op.drop_column("dav_object", "reminded_for")
