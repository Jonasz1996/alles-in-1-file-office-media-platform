"""Voeding: voedingsmiddelen, plannen met maaltijden en het dagboek (plugin voeding)

Revision ID: 0064
Revises: 0063
Create Date: 2026-12-13 23:00:00.000000

Het voedingsdeel van wger (Jonas 13-12, wger uitzetten; docs/voeding.md). Vijf nieuwe tabellen:
food_item (waarden per 100 g), food_plan (doelen), food_meal en food_meal_item (vaste
maaltijden van een plan) en food_log (het dagboek). De downgrade haalt ze weg, met alles wat
erin staat.

Keten: ... -> 0062 (downloader) -> 0063 (workouts: meer) -> 0064 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0064"
down_revision = "0063"
branch_labels = None
depends_on = None


def _owner() -> sa.Column:
    return sa.Column(
        "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
    )


def upgrade() -> None:
    op.create_table(
        "food_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _owner(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("brand", sa.String(120), nullable=False),
        sa.Column("barcode", sa.String(32), nullable=False),
        sa.Column("kcal", sa.Float(), nullable=False),
        sa.Column("protein", sa.Float(), nullable=False),
        sa.Column("carbs", sa.Float(), nullable=False),
        sa.Column("sugar", sa.Float(), nullable=True),
        sa.Column("fat", sa.Float(), nullable=False),
        sa.Column("sat_fat", sa.Float(), nullable=True),
        sa.Column("fiber", sa.Float(), nullable=True),
        sa.Column("salt", sa.Float(), nullable=True),
        sa.Column("unit_name", sa.String(40), nullable=False),
        sa.Column("unit_g", sa.Float(), nullable=True),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=False),
        sa.Column("favorite", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_food_item_owner_barcode", "food_item", ["owner_id", "barcode"])
    op.create_table(
        "food_plan",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _owner(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("goal_kcal", sa.Float(), nullable=True),
        sa.Column("goal_protein", sa.Float(), nullable=True),
        sa.Column("goal_carbs", sa.Float(), nullable=True),
        sa.Column("goal_fat", sa.Float(), nullable=True),
        sa.Column("goal_fiber", sa.Float(), nullable=True),
        sa.Column("only_log", sa.Boolean(), nullable=False),
        sa.Column("start", sa.Date(), nullable=True),
        sa.Column("end", sa.Date(), nullable=True),
        sa.Column("wger_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_food_plan_owner_id", "food_plan", ["owner_id"])
    op.create_table(
        "food_meal",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "plan_id",
            sa.Uuid(),
            sa.ForeignKey("food_plan.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("time", sa.String(5), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_food_meal_plan_id", "food_meal", ["plan_id"])
    op.create_table(
        "food_meal_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "meal_id",
            sa.Uuid(),
            sa.ForeignKey("food_meal.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("food_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("grams", sa.Float(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
    )
    op.create_index("ix_food_meal_item_meal_id", "food_meal_item", ["meal_id"])
    op.create_table(
        "food_log",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _owner(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("time", sa.String(5), nullable=False),
        sa.Column("meal", sa.String(60), nullable=False),
        sa.Column(
            "item_id",
            sa.Uuid(),
            sa.ForeignKey("food_item.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("grams", sa.Float(), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.Column("wger_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_food_log_owner_day", "food_log", ["owner_id", "day"])


def downgrade() -> None:
    op.drop_index("ix_food_log_owner_day", table_name="food_log")
    op.drop_table("food_log")
    op.drop_index("ix_food_meal_item_meal_id", table_name="food_meal_item")
    op.drop_table("food_meal_item")
    op.drop_index("ix_food_meal_plan_id", table_name="food_meal")
    op.drop_table("food_meal")
    op.drop_index("ix_food_plan_owner_id", table_name="food_plan")
    op.drop_table("food_plan")
    op.drop_index("ix_food_item_owner_barcode", table_name="food_item")
    op.drop_table("food_item")
