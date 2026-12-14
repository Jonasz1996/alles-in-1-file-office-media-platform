"""transfer: Overdracht aanvullen tegenover Gokapi en transfer.sh (plugin overdracht, 13-12)

Revision ID: 0066
Revises: 0065
Create Date: 2026-12-13 19:00:00.000000

Nieuwe kolommen in transfer (eind-tot-eind-versleuteling, toegelaten IP-adressen, beschikbaar
vanaf, bandbreedtegrens, herinnering vóór het verlopen, login voor SFTP/SMB/FTP/NFS), in
transfer_log (welke link, via welk protocol) en een nieuwe tabel transfer_link (een link per
ontvanger met een eigen maximum). Bestaande overdrachten blijven zoals ze waren. De downgrade
haalt alles weer weg.

Keten: ... -> 0058 (workouts) -> 0059 (meldingen) -> ... -> 0065 (boeken lezen) -> 0066 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0066"
down_revision = "0065"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transfer") as batch:
        batch.add_column(sa.Column("e2e", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("e2e_meta", sa.Text(), nullable=True))
        batch.add_column(sa.Column("allowed_ips", sa.Text(), nullable=False, server_default=""))
        batch.add_column(sa.Column("available_from", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("rate_kbps", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("reminded_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("nas_login", sa.String(64), nullable=True))
        batch.add_column(sa.Column("nas_secret", sa.String(255), nullable=True))
        batch.add_column(sa.Column("nas_nt", sa.String(64), nullable=True))
    op.create_index("ix_transfer_nas_login", "transfer", ["nas_login"], unique=True)
    op.create_table(
        "transfer_link",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "transfer_id",
            sa.Uuid(),
            sa.ForeignKey("transfer.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("token", sa.String(64), nullable=False, unique=True),
        sa.Column("label", sa.String(100), nullable=False),
        sa.Column("max_downloads", sa.Integer(), nullable=True),
        sa.Column("downloads", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("transfer_log") as batch:
        batch.add_column(sa.Column("link_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("via", sa.String(8), nullable=False, server_default="web"))


def downgrade() -> None:
    with op.batch_alter_table("transfer_log") as batch:
        batch.drop_column("via")
        batch.drop_column("link_id")
    op.drop_table("transfer_link")
    op.drop_index("ix_transfer_nas_login", table_name="transfer")
    with op.batch_alter_table("transfer") as batch:
        for name in (
            "nas_nt",
            "nas_secret",
            "nas_login",
            "reminded_at",
            "rate_kbps",
            "available_from",
            "allowed_ips",
            "e2e_meta",
            "e2e",
        ):
            batch.drop_column(name)
