"""virus_result: de laatste virusscan per inhoud (de status per bestand in Bestanden)

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-01 21:00:00.000000

Een nieuwe tabel, op SQLite en PostgreSQL gelijk: per blob de laatste uitslag van de
virusscan (schoon, besmet, te_groot, fout), de naam van wat gevonden werd en wanneer. Weg met
de blob (ON DELETE CASCADE). De downgrade haalt de tabel weg.

Keten: ... -> 0042 (agenda-feed) -> 0043 (torrent-map) -> 0044 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0044"
down_revision = "0043"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "virus_result",
        sa.Column(
            "blob_sha",
            sa.String(64),
            sa.ForeignKey("blob.sha256", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("signature", sa.String(200), nullable=True),
        sa.Column("scanned_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("virus_result")
