"""workout_*, body_weight: Workouts (plugin workouts, vervangt wger)

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-08 02:30:00.000000

Zes nieuwe tabellen, op SQLite en PostgreSQL gelijk: oefeningen (standaard en eigen), schema's
met hun oefeningen per dag, trainingen met hun sets, en het lichaamsgewicht per dag. Niets aan
bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0056 (boeken) -> 0057 (toestel zoeken) -> 0058 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0058"
down_revision = "0057"
branch_labels = None
depends_on = None


def _user(nullable: bool = False) -> sa.Column:
    return sa.Column(
        "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=nullable
    )


def upgrade() -> None:
    op.create_table(
        "workout_exercise",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(nullable=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("name_en", sa.String(120), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("equipment", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("wger_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workout_exercise_owner_id", "workout_exercise", ["owner_id"])
    op.create_table(
        "workout_routine",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False),
        sa.Column("wger_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workout_routine_owner_id", "workout_routine", ["owner_id"])
    op.create_table(
        "workout_routine_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "routine_id",
            sa.Uuid(),
            sa.ForeignKey("workout_routine.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.String(60), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "exercise_id",
            sa.Uuid(),
            sa.ForeignKey("workout_exercise.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sets", sa.Integer(), nullable=False),
        sa.Column("reps", sa.String(20), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("rest_s", sa.Integer(), nullable=True),
        sa.Column("note", sa.String(300), nullable=False),
    )
    op.create_index("ix_workout_routine_item_routine_id", "workout_routine_item", ["routine_id"])
    op.create_table(
        "workout_session",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column(
            "routine_id",
            sa.Uuid(),
            sa.ForeignKey("workout_routine.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("day", sa.String(60), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("impression", sa.Integer(), nullable=True),
        sa.Column("wger_id", sa.String(60), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_workout_session_owner_start", "workout_session", ["owner_id", "started_at"])
    op.create_table(
        "workout_set",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "session_id",
            sa.Uuid(),
            sa.ForeignKey("workout_session.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "exercise_id",
            sa.Uuid(),
            sa.ForeignKey("workout_exercise.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("reps", sa.Integer(), nullable=True),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("seconds", sa.Integer(), nullable=True),
        sa.Column("distance", sa.Float(), nullable=True),
        sa.Column("rir", sa.Float(), nullable=True),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
    )
    op.create_index("ix_workout_set_session_id", "workout_set", ["session_id"])
    op.create_index("ix_workout_set_exercise_id", "workout_set", ["exercise_id"])
    op.create_table(
        "body_weight",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _user(),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.UniqueConstraint("owner_id", "day", name="uq_body_weight_day"),
    )


def downgrade() -> None:
    op.drop_table("body_weight")
    op.drop_index("ix_workout_set_exercise_id", table_name="workout_set")
    op.drop_index("ix_workout_set_session_id", table_name="workout_set")
    op.drop_table("workout_set")
    op.drop_index("ix_workout_session_owner_start", table_name="workout_session")
    op.drop_table("workout_session")
    op.drop_index("ix_workout_routine_item_routine_id", table_name="workout_routine_item")
    op.drop_table("workout_routine_item")
    op.drop_index("ix_workout_routine_owner_id", table_name="workout_routine")
    op.drop_table("workout_routine")
    op.drop_index("ix_workout_exercise_owner_id", table_name="workout_exercise")
    op.drop_table("workout_exercise")
