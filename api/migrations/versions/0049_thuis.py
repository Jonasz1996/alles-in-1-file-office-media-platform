"""home_item, home_log, home_reminder en net_result: Thuis en Netwerk testen (plugins thuis-*,
netwerk-*)

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-07 13:00:00.000000

Vier nieuwe tabellen, op SQLite en PostgreSQL gelijk. Alle plugins van Thuis (voertuigen,
planten, inventaris, huisonderhoud, vaste kosten, recepten, boodschappen, documentenkluis,
verbruik) bewaren hun dingen in home_item (soort + velden als JSON), wat er mee gebeurde in
home_log (tanken, onderhoud, water geven, meterstanden, …) en hun herinneringen in
home_reminder. Netwerk testen bewaart snelheidstests en site-checks in net_result. Weg met de
gebruiker (ON DELETE CASCADE); een log en een herinnering ook met hun ding. Niets aan bestaande
tabellen. De downgrade haalt ze weg.

Keten: ... -> 0047 (agenda-verversen) -> 0048 (transfer) -> 0049 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0049"
down_revision = "0048"
branch_labels = None
depends_on = None


def _user():
    return sa.Column(
        "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "home_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column(
            "folder_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("source", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_home_item_user_kind", "home_item", ["user_id", "kind"])
    op.create_table(
        "home_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("home_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(120), nullable=True),
    )
    op.create_index("ix_home_log_item_at", "home_log", ["item_id", "at"])
    op.create_table(
        "home_reminder",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("home_item.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("plugin", sa.String(40), nullable=False),
        sa.Column("key", sa.String(40), nullable=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("due", sa.Date(), nullable=False),
        sa.Column("every", sa.Integer(), nullable=True),
        sa.Column("unit", sa.String(8), nullable=False, server_default="day"),
        sa.Column("lead_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notified_for", sa.Date(), nullable=True),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_home_reminder_user", "home_reminder", ["user_id"])
    op.create_index("ix_home_reminder_due", "home_reminder", ["due"])
    op.create_index("ix_home_reminder_item", "home_reminder", ["item_id"])
    op.create_table(
        "net_result",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("target", sa.String(500), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )
    op.create_index("ix_net_result_user_kind_at", "net_result", ["user_id", "kind", "at"])


def downgrade() -> None:
    op.drop_index("ix_net_result_user_kind_at", table_name="net_result")
    op.drop_table("net_result")
    op.drop_index("ix_home_reminder_item", table_name="home_reminder")
    op.drop_index("ix_home_reminder_due", table_name="home_reminder")
    op.drop_index("ix_home_reminder_user", table_name="home_reminder")
    op.drop_table("home_reminder")
    op.drop_index("ix_home_log_item_at", table_name="home_log")
    op.drop_table("home_log")
    op.drop_index("ix_home_item_user_kind", table_name="home_item")
    op.drop_table("home_item")
