"""meldingen: het belletje in de web-app (BACKLOG punt 7)

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-30 22:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: notification (app.models.Notification).
Niets bestaands verandert; de downgrade haalt de tabel weg, en daarmee alle meldingen (die
zijn er alleen ter informatie: niets anders gaat verloren).

Keten: ... -> 0027 (beveiligingslog) -> 0028 (agenda en contacten) -> 0029 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("link", sa.String(length=500), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_notification_user_at", "notification", ["user_id", "at"])


def downgrade() -> None:
    op.drop_index("ix_notification_user_at", table_name="notification")
    op.drop_table("notification")
