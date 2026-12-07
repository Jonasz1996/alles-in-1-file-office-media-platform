"""budget_*: het budget (plugin budget, vervangt Actual Budget)

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-07 14:00:00.000000

Negen nieuwe tabellen, op SQLite en PostgreSQL gelijk: budget_book (een budget, van één
eigenaar, met leden), budget_account (rekeningen), budget_group en budget_category
(enveloppen in groepen), budget_payee (begunstigden), budget_tx (transacties, gesplitst via
parent_id, overschrijvingen via transfer_id), budget_month (per maand per envelop het
gebudgetteerde bedrag), budget_rule (regels) en budget_schedule (vaste transacties). Bedragen
in centen (BIGINT). Alles weg met het boek (ON DELETE CASCADE), het boek weg met zijn eigenaar.
Niets aan bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0048 (transfer) -> 0049 (thuis) -> 0050 (gesprekken) -> 0051 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0051"
down_revision = "0050"
branch_labels = None
depends_on = None


def _book():
    return sa.Column(
        "book_id",
        sa.Uuid(),
        sa.ForeignKey("budget_book.id", ondelete="CASCADE"),
        nullable=False,
    )


def _ref(name: str, table: str, ondelete: str = "SET NULL", nullable: bool = True):
    return sa.Column(
        name, sa.Uuid(), sa.ForeignKey(f"{table}.id", ondelete=ondelete), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "budget_book",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id",
            sa.Uuid(),
            sa.ForeignKey("user.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("members", sa.JSON(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "budget_account",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="checking"),
        sa.Column("on_budget", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("closed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_budget_account_book", "budget_account", ["book_id"])
    op.create_table(
        "budget_group",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_income", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source", sa.String(120), nullable=True),
    )
    op.create_index("ix_budget_group_book", "budget_group", ["book_id"])
    op.create_table(
        "budget_category",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        _ref("group_id", "budget_group", "CASCADE", nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("rollover", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("goal", sa.JSON(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source", sa.String(120), nullable=True),
    )
    op.create_index("ix_budget_category_book", "budget_category", ["book_id"])
    op.create_table(
        "budget_payee",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        sa.Column("name", sa.String(300), nullable=False),
        _ref("category_id", "budget_category"),
        sa.Column("source", sa.String(120), nullable=True),
    )
    op.create_index("ix_budget_payee_book_name", "budget_payee", ["book_id", "name"])
    op.create_table(
        "budget_tx",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        _ref("account_id", "budget_account", "CASCADE", nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        _ref("payee_id", "budget_payee"),
        _ref("category_id", "budget_category"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("cleared", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reconciled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_parent", sa.Boolean(), nullable=False, server_default=sa.false()),
        _ref("parent_id", "budget_tx", "CASCADE"),
        sa.Column("transfer_id", sa.Uuid(), nullable=True),
        sa.Column("schedule_id", sa.Uuid(), nullable=True),
        sa.Column("imported_id", sa.String(120), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_budget_tx_book_date", "budget_tx", ["book_id", "date"])
    op.create_index("ix_budget_tx_account_date", "budget_tx", ["account_id", "date"])
    op.create_index("ix_budget_tx_category", "budget_tx", ["category_id"])
    op.create_index("ix_budget_tx_parent", "budget_tx", ["parent_id"])
    op.create_index("ix_budget_tx_imported", "budget_tx", ["account_id", "imported_id"])
    op.create_table(
        "budget_month",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        _ref("category_id", "budget_category", "CASCADE", nullable=False),
        sa.Column("month", sa.Integer(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint("category_id", "month", name="uq_budget_month_category"),
    )
    op.create_index("ix_budget_month_book", "budget_month", ["book_id", "month"])
    op.create_table(
        "budget_rule",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        sa.Column("conditions", sa.JSON(), nullable=False),
        sa.Column("actions", sa.JSON(), nullable=False),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_budget_rule_book", "budget_rule", ["book_id"])
    op.create_table(
        "budget_schedule",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _book(),
        sa.Column("name", sa.String(200), nullable=False),
        _ref("account_id", "budget_account", "CASCADE", nullable=False),
        _ref("payee_id", "budget_payee"),
        _ref("category_id", "budget_category"),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("next_date", sa.Date(), nullable=False),
        sa.Column("every", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("unit", sa.String(8), nullable=False, server_default="month"),
        sa.Column("auto", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("source", sa.String(120), nullable=True),
    )
    op.create_index("ix_budget_schedule_next", "budget_schedule", ["active", "next_date"])


def downgrade() -> None:
    op.drop_index("ix_budget_schedule_next", table_name="budget_schedule")
    op.drop_table("budget_schedule")
    op.drop_index("ix_budget_rule_book", table_name="budget_rule")
    op.drop_table("budget_rule")
    op.drop_index("ix_budget_month_book", table_name="budget_month")
    op.drop_table("budget_month")
    for ix in (
        "ix_budget_tx_imported",
        "ix_budget_tx_parent",
        "ix_budget_tx_category",
        "ix_budget_tx_account_date",
        "ix_budget_tx_book_date",
    ):
        op.drop_index(ix, table_name="budget_tx")
    op.drop_table("budget_tx")
    op.drop_index("ix_budget_payee_book_name", table_name="budget_payee")
    op.drop_table("budget_payee")
    op.drop_index("ix_budget_category_book", table_name="budget_category")
    op.drop_table("budget_category")
    op.drop_index("ix_budget_group_book", table_name="budget_group")
    op.drop_table("budget_group")
    op.drop_index("ix_budget_account_book", table_name="budget_account")
    op.drop_table("budget_account")
    op.drop_table("budget_book")
