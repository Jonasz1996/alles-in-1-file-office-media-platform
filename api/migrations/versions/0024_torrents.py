"""torrents: de pagina Torrents (zelf zoeken via Prowlarr, downloaden via qBittorrent)

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-29 19:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: torrent_request
(app.models.TorrentRequest, een verzoek van een gezinslid in eigen woorden) en torrent_download
(app.models.TorrentDownload, een release die een beheerder zelf koos, met zijn staat). Niets
bestaands verandert; de downgrade haalt de twee tabellen weg.

Keten: ... -> 0021 (Sport) -> 0022 (live tv) -> 0023 (Nextcloud, PR #3) -> 0024 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "torrent_request",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("text", sa.String(length=300), nullable=False),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('pending', 'downloading', 'done', 'declined')",
            name="ck_torrent_request_state",
        ),
        sa.CheckConstraint(
            "kind IN ('movie', 'show', 'music', 'other')", name="ck_torrent_request_kind"
        ),
    )
    op.create_index("ix_torrent_request_user_id", "torrent_request", ["user_id"])
    op.create_table(
        "torrent_download",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("release", sa.String(length=500), nullable=False),
        sa.Column("indexer", sa.String(length=200), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column(
            "library_id",
            sa.Uuid(),
            sa.ForeignKey("media_library.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "request_id",
            sa.Uuid(),
            sa.ForeignKey("torrent_request.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "started_by", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("reason", sa.String(length=200), nullable=True),
        sa.Column("staged", sa.String(length=500), nullable=True),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "state IN ('downloading', 'importing', 'imported', 'failed', 'stopped')",
            name="ck_torrent_download_state",
        ),
    )
    op.create_index("ix_torrent_download_request_id", "torrent_download", ["request_id"])


def downgrade() -> None:
    op.drop_index("ix_torrent_download_request_id", table_name="torrent_download")
    op.drop_table("torrent_download")
    op.drop_index("ix_torrent_request_user_id", table_name="torrent_request")
    op.drop_table("torrent_request")
