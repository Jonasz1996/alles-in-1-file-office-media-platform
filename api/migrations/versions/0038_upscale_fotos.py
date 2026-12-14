"""upscale-fotos: AI-upscaling ook voor foto's, met een stijl, en voor elke gebruiker

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-01 03:30:00.000000

Twee kolommen erbij in arr_upscale, op SQLite en PostgreSQL gelijk:
- kind: "video" (zoals tot nu) of "image" (een foto);
- preset: het model, "natuurlijk" (foto's en film, Real-ESRGAN x4plus) of "animatie"
  (tekeningen en tekenfilm, en het snelle videomodel).
Bestaande rijen worden video met animatie: dat model gebruikte de upscaler tot nu. De
downgrade haalt de kolommen weg; een foto in de rij wordt dan als video gelezen, dus die
rijen gaan eerst weg.

Keten: ... -> 0036 (herinneringen) -> 0037 (abonnementen zuinig) -> 0038 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0038"
down_revision = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Gewoon ADD COLUMN met een vaste standaard, geen batch (zie 0034)
    op.add_column(
        "arr_upscale",
        sa.Column("kind", sa.String(10), nullable=False, server_default="video"),
    )
    op.add_column(
        "arr_upscale",
        sa.Column("preset", sa.String(20), nullable=False, server_default="animatie"),
    )


def downgrade() -> None:
    op.execute("DELETE FROM arr_upscale WHERE kind = 'image'")
    op.drop_column("arr_upscale", "preset")
    op.drop_column("arr_upscale", "kind")
