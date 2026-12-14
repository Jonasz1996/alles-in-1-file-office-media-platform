"""dav: agenda's en adresboeken (CalDAV en CardDAV)

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-30 21:00:00.000000

Twee nieuwe tabellen, op SQLite en PostgreSQL gelijk: dav_collection (app.models.DavCollection)
en dav_object (app.models.DavObject). Niets bestaands verandert; de downgrade haalt de twee
tabellen weg, en daarmee alle afspraken en contacten (cli.DAV_LOST waarschuwt).

Keten: ... -> 0026 (teller foute wachtwoorden) -> 0027 (beveiligingslog) -> 0028 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dav_collection",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("color", sa.String(length=16), nullable=True),
        sa.Column("components", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("owner_id", "kind", "slug", name="uq_dav_collection_slug"),
        sa.CheckConstraint("kind IN ('calendar', 'addressbook')", name="ck_dav_collection_kind"),
    )
    op.create_index("ix_dav_collection_owner_id", "dav_collection", ["owner_id"])
    op.create_table(
        "dav_object",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "collection_id",
            sa.Uuid(),
            sa.ForeignKey("dav_collection.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("uid", sa.String(length=255), nullable=True),
        sa.Column("component", sa.String(length=16), nullable=True),
        sa.Column("etag", sa.String(length=64), nullable=False),
        sa.Column("data", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary", sa.String(length=300), nullable=True),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("deleted", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("collection_id", "name", name="uq_dav_object_name"),
    )
    op.create_index("ix_dav_object_seq", "dav_object", ["collection_id", "seq"])


def downgrade() -> None:
    op.drop_index("ix_dav_object_seq", table_name="dav_object")
    op.drop_table("dav_object")
    op.drop_index("ix_dav_collection_owner_id", table_name="dav_collection")
    op.drop_table("dav_collection")
