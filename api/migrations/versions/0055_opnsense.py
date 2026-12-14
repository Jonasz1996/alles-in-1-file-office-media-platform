"""opnsense_backup: de versies van de config van OPNsense (plugin opnsense)

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-07 20:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: elke versie van de config.xml van OPNsense
(gepland, met de hand of ingelezen), versleuteld in `content`, uniek per sha256 van de XML. Niets
aan bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0053 (sync) -> 0054 (webscraper) -> 0055 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0055"
down_revision = "0054"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "opnsense_backup",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_by",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("hostname", sa.String(255), nullable=False),
        sa.Column("revision_time", sa.String(40), nullable=False),
        sa.Column("revision_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revision_user", sa.String(200), nullable=False),
        sa.Column("revision_desc", sa.String(500), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.UniqueConstraint("sha256", name="uq_opnsense_backup_sha256"),
    )
    op.create_index("ix_opnsense_backup_created", "opnsense_backup", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_opnsense_backup_created", table_name="opnsense_backup")
    op.drop_table("opnsense_backup")
