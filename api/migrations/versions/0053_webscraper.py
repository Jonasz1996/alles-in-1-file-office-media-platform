"""scrape_job, scrape_item en scrape_run: de webscraper (plugin webscraper)

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-07 18:00:00.000000

Drie nieuwe tabellen, op SQLite en PostgreSQL gelijk: per gebruiker de opdrachten
(scrape_job), wat ze vonden (scrape_item, uniek per opdracht en sleutel) en de geschiedenis van
de runs (scrape_run). Weg met de gebruiker en met de opdracht (ON DELETE CASCADE). Niets aan
bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0050 (gesprekken) -> 0051 (budget) -> 0052 (boodschappen) -> 0053 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0053"
down_revision = "0052"
branch_labels = None
depends_on = None


def _job():
    return sa.Column(
        "job_id",
        sa.Uuid(),
        sa.ForeignKey("scrape_job.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "scrape_job",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("urls", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(10), nullable=False),
        sa.Column("method", sa.String(10), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("headers", sa.JSON(), nullable=True),
        sa.Column("item", sa.String(1000), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("next", sa.String(1000), nullable=False),
        sa.Column("max_pages", sa.Integer(), nullable=False),
        sa.Column("detail_field", sa.String(60), nullable=False),
        sa.Column("detail_fields", sa.JSON(), nullable=False),
        sa.Column("delay_ms", sa.Integer(), nullable=False),
        sa.Column("interval_min", sa.Integer(), nullable=True),
        sa.Column("notify", sa.String(10), nullable=False),
        sa.Column("webhook", sa.String(2000), nullable=False),
        sa.Column("keep", sa.Integer(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("feed_key", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("running_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_ok_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(20), nullable=True),
        sa.Column("last_error", sa.String(300), nullable=True),
        sa.Column("last_new", sa.Integer(), nullable=False),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("feed_key", name="uq_scrape_job_feed_key"),
    )
    op.create_index("ix_scrape_job_user", "scrape_job", ["user_id"])
    op.create_index("ix_scrape_job_next", "scrape_job", ["next_run_at"])
    op.create_table(
        "scrape_item",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _job(),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("pos", sa.Integer(), nullable=False),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("prev", sa.JSON(), nullable=True),
        sa.Column("detail", sa.JSON(), nullable=True),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detail_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("job_id", "key", name="uq_scrape_item_key"),
    )
    op.create_index("ix_scrape_item_job_first", "scrape_item", ["job_id", "first_seen"])
    op.create_table(
        "scrape_run",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _job(),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("manual", sa.Boolean(), nullable=False),
        sa.Column("pages", sa.Integer(), nullable=False),
        sa.Column("found", sa.Integer(), nullable=False),
        sa.Column("new", sa.Integer(), nullable=False),
        sa.Column("changed", sa.Integer(), nullable=False),
        sa.Column("gone", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
    )
    op.create_index("ix_scrape_run_job_started", "scrape_run", ["job_id", "started_at"])


def downgrade() -> None:
    op.drop_index("ix_scrape_run_job_started", table_name="scrape_run")
    op.drop_table("scrape_run")
    op.drop_index("ix_scrape_item_job_first", table_name="scrape_item")
    op.drop_table("scrape_item")
    op.drop_index("ix_scrape_job_next", table_name="scrape_job")
    op.drop_index("ix_scrape_job_user", table_name="scrape_job")
    op.drop_table("scrape_job")
