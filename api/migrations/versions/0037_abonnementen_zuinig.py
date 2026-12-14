"""abonnementen-zuinig: ETag, Last-Modified en sha-256 per abonnement (BACKLOG punt 50)

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-01 06:00:00.000000

Drie kolommen erbij in dav_collection, op SQLite en PostgreSQL gelijk: source_etag,
source_modified en source_hash. app.subscriptions vraagt daarmee de volgende keer met
If-None-Match / If-Modified-Since, en slaat bij dezelfde inhoud het vergelijken over. Leeg bij
een gewone agenda en na de upgrade (de eerste ophaling vult ze). Niets bestaands verandert; de
downgrade haalt ze weg.

Keten: ... -> 0035 (agenda's delen) -> 0036 (herinneringen) -> 0037 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0037"
down_revision = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Gewoon ADD COLUMN, geen batch (zie 0034)
    op.add_column("dav_collection", sa.Column("source_etag", sa.String(300), nullable=True))
    op.add_column("dav_collection", sa.Column("source_modified", sa.String(100), nullable=True))
    op.add_column("dav_collection", sa.Column("source_hash", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("dav_collection", "source_hash")
    op.drop_column("dav_collection", "source_modified")
    op.drop_column("dav_collection", "source_etag")
