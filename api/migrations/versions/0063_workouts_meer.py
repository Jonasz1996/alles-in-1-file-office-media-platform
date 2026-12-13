"""Workouts: spieren, supersets, progressie, planning, rust, lichaamsmaten en voortgangsfoto's

Revision ID: 0063
Revises: 0062
Create Date: 2026-12-13 21:30:00.000000

Wat wger had en Workouts nog niet (docs/workouts.md, "Alles van wger"). Kolommen erbij, op
SQLite en PostgreSQL gelijk (bestaande rijen krijgen een lege waarde):

- workout_exercise: muscles, muscles2 (JSON, standaard []), aliases;
- workout_routine: start, end, schedule (JSON, standaard {});
- workout_routine_item: superset, rir, progression (JSON);
- workout_set: rest_s.

En drie nieuwe tabellen: workout_measure_cat, workout_measure en workout_photo. De downgrade
haalt alles weg (de maten en de koppeling van de foto's zijn dan weg; de foto's blijven in
Bestanden).

Keten: ... -> 0061 (sport: uitrusting) -> 0062 (downloader) -> 0063 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0063"
down_revision = "0062"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "workout_exercise", sa.Column("muscles", sa.JSON(), server_default="[]", nullable=False)
    )
    op.add_column(
        "workout_exercise", sa.Column("muscles2", sa.JSON(), server_default="[]", nullable=False)
    )
    op.add_column(
        "workout_exercise",
        sa.Column("aliases", sa.String(300), server_default="", nullable=False),
    )
    op.add_column("workout_routine", sa.Column("start", sa.Date(), nullable=True))
    op.add_column("workout_routine", sa.Column("end", sa.Date(), nullable=True))
    op.add_column(
        "workout_routine", sa.Column("schedule", sa.JSON(), server_default="{}", nullable=False)
    )
    op.add_column(
        "workout_routine_item",
        sa.Column("superset", sa.String(4), server_default="", nullable=False),
    )
    op.add_column("workout_routine_item", sa.Column("rir", sa.Float(), nullable=True))
    op.add_column("workout_routine_item", sa.Column("progression", sa.JSON(), nullable=True))
    op.add_column("workout_set", sa.Column("rest_s", sa.Integer(), nullable=True))

    op.create_table(
        "workout_measure_cat",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("unit", sa.String(12), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("wger_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_workout_measure_cat_owner_id", "workout_measure_cat", ["owner_id"])
    op.create_table(
        "workout_measure",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "cat_id",
            sa.Uuid(),
            sa.ForeignKey("workout_measure_cat.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.UniqueConstraint("cat_id", "day", name="uq_workout_measure_day"),
    )
    op.create_table(
        "workout_photo",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "owner_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "node_id", sa.Uuid(), sa.ForeignKey("node.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("note", sa.String(300), nullable=False),
        sa.Column("wger_id", sa.Integer(), nullable=True),
    )
    op.create_index("ix_workout_photo_owner_day", "workout_photo", ["owner_id", "day"])


def downgrade() -> None:
    op.drop_index("ix_workout_photo_owner_day", table_name="workout_photo")
    op.drop_table("workout_photo")
    op.drop_table("workout_measure")
    op.drop_index("ix_workout_measure_cat_owner_id", table_name="workout_measure_cat")
    op.drop_table("workout_measure_cat")
    with op.batch_alter_table("workout_set") as b:
        b.drop_column("rest_s")
    with op.batch_alter_table("workout_routine_item") as b:
        b.drop_column("progression")
        b.drop_column("rir")
        b.drop_column("superset")
    with op.batch_alter_table("workout_routine") as b:
        b.drop_column("schedule")
        b.drop_column("end")
        b.drop_column("start")
    with op.batch_alter_table("workout_exercise") as b:
        b.drop_column("aliases")
        b.drop_column("muscles2")
        b.drop_column("muscles")
