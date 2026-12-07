"""shop_*: boodschappenlijsten (plugin boodschappen)

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-07 14:30:00.000000

Vier nieuwe tabellen, op SQLite en PostgreSQL gelijk: shop_list (een lijst, van één eigenaar),
shop_member (wie meedoet), shop_item (wat erop staat, met afdeling en vinkje) en shop_known (wat
de lijst al eens had: suggesties en de gekozen afdeling). Alles weg met de lijst (ON DELETE
CASCADE), de lijst weg met zijn eigenaar. Niets aan bestaande tabellen: de oude boodschappen van
Thuis → Recepten verhuizen pas als de gebruiker de nieuwe pagina opent. De downgrade haalt de
tabellen weg.

Keten: ... -> 0050 (gesprekken) -> 0051 (budget) -> 0052 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "shop_list",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shop_list_owner_id", "shop_list", ["owner_id"])
    op.create_table(
        "shop_member",
        sa.Column(
            "list_id",
            sa.Uuid(),
            sa.ForeignKey("shop_list.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True
        ),
    )
    op.create_index("ix_shop_member_user_id", "shop_member", ["user_id"])
    op.create_table(
        "shop_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "list_id",
            sa.Uuid(),
            sa.ForeignKey("shop_list.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("amount", sa.String(60), nullable=False, server_default=""),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("category", sa.String(24), nullable=False, server_default="overig"),
        sa.Column("checked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "added_by", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("recipe", sa.String(200), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_shop_item_list", "shop_item", ["list_id", "checked"])
    op.create_table(
        "shop_known",
        sa.Column(
            "list_id",
            sa.Uuid(),
            sa.ForeignKey("shop_list.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("key", sa.String(200), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(24), nullable=False, server_default="overig"),
        sa.Column("times", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("shop_known")
    op.drop_index("ix_shop_item_list", table_name="shop_item")
    op.drop_table("shop_item")
    op.drop_index("ix_shop_member_user_id", table_name="shop_member")
    op.drop_table("shop_member")
    op.drop_index("ix_shop_list_owner_id", table_name="shop_list")
    op.drop_table("shop_list")
