"""passkeys: wachtwoordloos inloggen met WebAuthn (BACKLOG punt 8)

Revision ID: 0030
Revises: 0029
Create Date: 2026-11-30 23:00:00.000000

Eén nieuwe tabel, op SQLite en PostgreSQL gelijk: passkey (app.models.Passkey). Niets bestaands
verandert; de downgrade haalt de tabel weg (cli.PASSKEY_LOST waarschuwt: inloggen gaat daarna
weer met wachtwoord en 2FA).

Keten: ... -> 0028 (agenda en contacten) -> 0029 (meldingen) -> 0030 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "passkey",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("credential_id", sa.LargeBinary(length=1023), nullable=False, unique=True),
        sa.Column("public_key", sa.LargeBinary(length=2048), nullable=False),
        sa.Column("alg", sa.Integer(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_passkey_user_id", "passkey", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_passkey_user_id", table_name="passkey")
    op.drop_table("passkey")
