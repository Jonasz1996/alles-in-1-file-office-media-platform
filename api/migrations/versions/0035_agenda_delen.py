"""agenda's delen met een gebruiker of groep (BACKLOG punt 14)

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-01 03:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: dav_share (app.models.DavShare). Niets
bestaands verandert; de downgrade haalt de tabel weg (de delingen gaan weg, de agenda's en hun
afspraken blijven bij de eigenaar).

Keten: ... -> 0033 (opmerkingen) -> 0034 (agenda-abonnementen) -> 0035 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dav_share",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "collection_id",
            sa.Uuid(),
            sa.ForeignKey("dav_collection.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "grantee_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=True
        ),
        sa.Column(
            "group_id",
            sa.Uuid(),
            sa.ForeignKey("user_group.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("permission", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("collection_id", "grantee_id", name="uq_dav_share_user"),
        sa.UniqueConstraint("collection_id", "group_id", name="uq_dav_share_group"),
        sa.CheckConstraint("permission IN ('read', 'write')", name="ck_dav_share_permission"),
        sa.CheckConstraint(
            "(grantee_id IS NULL) <> (group_id IS NULL)", name="ck_dav_share_one_target"
        ),
    )
    op.create_index("ix_dav_share_collection_id", "dav_share", ["collection_id"])
    op.create_index("ix_dav_share_grantee_id", "dav_share", ["grantee_id"])
    op.create_index("ix_dav_share_group_id", "dav_share", ["group_id"])


def downgrade() -> None:
    op.drop_index("ix_dav_share_group_id", table_name="dav_share")
    op.drop_index("ix_dav_share_grantee_id", table_name="dav_share")
    op.drop_index("ix_dav_share_collection_id", table_name="dav_share")
    op.drop_table("dav_share")
