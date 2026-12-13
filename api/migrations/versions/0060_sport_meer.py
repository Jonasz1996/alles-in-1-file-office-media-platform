"""sport_activity: calorieën, meta en ext_id (FIT, activiteiten zonder bestand, FitTrackee)

Revision ID: 0060
Revises: 0059
Create Date: 2026-12-13 18:30:00.000000

Drie kolommen erbij in sport_activity, op SQLite en PostgreSQL gelijk (gewone ADD COLUMN, geen
batch): calories (uit het bestand of zelf ingevuld), meta (wat een import meebracht: weer,
beschrijving, ...) en ext_id (de activiteit in een andere app, "fittrackee:<id>"), met een index op
(owner_id, ext_id). Bestaande activiteiten krijgen meta {} en de rest leeg. De downgrade haalt ze
weg (de calorieën en wat een import meebracht zijn dan weg; de activiteiten zelf blijven).

Keten: ... -> 0058 (workouts) -> 0059 (meldingen) -> 0060 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0060"
down_revision = "0059"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sport_activity", sa.Column("calories", sa.Float(), nullable=True))
    op.add_column(
        "sport_activity",
        sa.Column("meta", sa.JSON(), server_default="{}", nullable=False),
    )
    op.add_column("sport_activity", sa.Column("ext_id", sa.String(length=80), nullable=True))
    op.create_index("ix_sport_activity_owner_ext", "sport_activity", ["owner_id", "ext_id"])


def downgrade() -> None:
    op.drop_index("ix_sport_activity_owner_ext", table_name="sport_activity")
    # Een kolom weghalen: op SQLite (3.35+) en PostgreSQL rechtstreeks, zonder de tabel te
    # herbouwen
    op.drop_column("sport_activity", "ext_id")
    op.drop_column("sport_activity", "meta")
    op.drop_column("sport_activity", "calories")
