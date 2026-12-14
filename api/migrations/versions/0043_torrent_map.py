"""torrent-map: een torrent downloaden naar elke map in Bestanden, niet alleen naar een bibliotheek

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-01 11:45:00.000000

Eén nieuwe kolom op torrent_download, op SQLite en PostgreSQL gelijk:
- folder_id: de map (node) waar de download in komt, als het geen bibliotheek is. Zonder
  foreign key (een kolom toevoegen zonder batch, geen herbouw op SQLite); de app kijkt bij het
  importeren of de map er nog is.
De downgrade haalt de kolom weg.

Keten: ... -> 0041 (inzichten) -> 0042 (agenda-feed) -> 0043 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0043"
down_revision = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("torrent_download", sa.Column("folder_id", sa.Uuid(), nullable=True))


def downgrade() -> None:
    op.drop_column("torrent_download", "folder_id")
