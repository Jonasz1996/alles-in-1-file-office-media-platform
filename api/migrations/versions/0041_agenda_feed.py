"""agenda-feed: een geheim iCal-adres per agenda, alleen lezen (plugin agenda)

Revision ID: 0041
Revises: 0040
Create Date: 2026-12-01 09:00:00.000000

Eén nieuwe kolom op dav_collection, op SQLite en PostgreSQL gelijk:
- feed_key: de sleutel van het feed-adres /ics/<login>/<agenda>.ics?key=… (leeg = geen feed).
  Zoals de token van een publieke link staat hij leesbaar, zodat de web-app het adres opnieuw kan
  tonen; uniek, zodat twee agenda's nooit dezelfde hebben.
Een kolom toevoegen zonder batch (op SQLite geen herbouw van de tabel). De downgrade haalt de
kolom weg; de afspraken blijven.

Keten: ... -> 0039 (nas-sync) -> 0040 (nas-map) -> 0041 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0041"
down_revision = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dav_collection", sa.Column("feed_key", sa.String(64), nullable=True))
    op.create_index("ix_dav_collection_feed_key", "dav_collection", ["feed_key"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_dav_collection_feed_key", table_name="dav_collection")
    op.drop_column("dav_collection", "feed_key")
