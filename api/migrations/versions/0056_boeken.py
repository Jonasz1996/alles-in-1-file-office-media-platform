"""book_author, book en book_grab: de boeken (plugin boeken, vervangt Readarr)

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-07 21:00:00.000000

Drie nieuwe tabellen, op SQLite en PostgreSQL gelijk: per bibliotheek Boeken de schrijvers
(book_author), hun boeken (book) en de releases die de app voor een boek koos (book_grab). Weg
met de bibliotheek, de schrijver en het boek (ON DELETE CASCADE); wie iets toevoegde wordt NULL
als die gebruiker weggaat. De bestanden zelf staan gewoon in Bestanden en blijven altijd. Niets
aan bestaande tabellen. De downgrade haalt ze weg.

Keten: ... -> 0054 (webscraper) -> 0055 (opnsense) -> 0056 (deze).
"""

import sqlalchemy as sa
from alembic import op

revision = "0056"
down_revision = "0055"
branch_labels = None
depends_on = None


def _library():
    return sa.Column(
        "library_id",
        sa.Uuid(),
        sa.ForeignKey("media_library.id", ondelete="CASCADE"),
        nullable=False,
    )


def _user(name: str):
    return sa.Column(name, sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True)


def upgrade() -> None:
    op.create_table(
        "book_author",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _library(),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("sort_name", sa.String(300), nullable=False),
        sa.Column("ol_key", sa.String(20), nullable=True),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("photo_id", sa.Integer(), nullable=True),
        sa.Column("photo", sa.String(64), nullable=True),
        sa.Column("path", sa.String(255), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False),
        sa.Column("monitor_new", sa.String(8), nullable=False),
        sa.Column("want", sa.String(10), nullable=False),
        sa.Column("source", sa.String(12), nullable=False),
        sa.Column("ids", sa.JSON(), nullable=False),
        _user("added_by"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("library_id", "ol_key", name="uq_book_author_ol"),
    )
    op.create_index("ix_book_author_library", "book_author", ["library_id"])
    op.create_table(
        "book",
        sa.Column("id", sa.Uuid(), primary_key=True),
        _library(),
        sa.Column(
            "author_id",
            sa.Uuid(),
            sa.ForeignKey("book_author.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(500), nullable=False),
        sa.Column("alt_titles", sa.JSON(), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("release_date", sa.Date(), nullable=True),
        sa.Column("ol_key", sa.String(20), nullable=True),
        sa.Column("isbn", sa.String(20), nullable=True),
        sa.Column("series", sa.String(300), nullable=True),
        sa.Column("series_pos", sa.String(20), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("language", sa.String(8), nullable=True),
        sa.Column("pages", sa.Integer(), nullable=True),
        sa.Column("cover_id", sa.Integer(), nullable=True),
        sa.Column("cover_url", sa.String(1000), nullable=True),
        sa.Column("cover", sa.String(64), nullable=True),
        sa.Column("monitored", sa.Boolean(), nullable=False),
        sa.Column("want", sa.String(10), nullable=False),
        sa.Column("path", sa.String(1000), nullable=True),
        sa.Column("source", sa.String(12), nullable=False),
        sa.Column("ids", sa.JSON(), nullable=False),
        _user("added_by"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("searched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("enriched_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("library_id", "ol_key", name="uq_book_ol"),
    )
    op.create_index("ix_book_library", "book", ["library_id"])
    op.create_index("ix_book_author", "book", ["author_id"])
    op.create_table(
        "book_grab",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "book_id", sa.Uuid(), sa.ForeignKey("book.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("format", sa.String(10), nullable=False),
        sa.Column("release", sa.String(500), nullable=False),
        sa.Column("indexer", sa.String(200), nullable=False),
        sa.Column("guid", sa.String(1000), nullable=False),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column("quality", sa.String(20), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("progress", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(200), nullable=True),
        sa.Column("staged", sa.String(500), nullable=True),
        _user("started_by"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("done_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_book_grab_book", "book_grab", ["book_id"])
    op.create_index("ix_book_grab_state", "book_grab", ["state"])


def downgrade() -> None:
    op.drop_index("ix_book_grab_state", table_name="book_grab")
    op.drop_index("ix_book_grab_book", table_name="book_grab")
    op.drop_table("book_grab")
    op.drop_index("ix_book_author", table_name="book")
    op.drop_index("ix_book_library", table_name="book")
    op.drop_table("book")
    op.drop_index("ix_book_author_library", table_name="book_author")
    op.drop_table("book_author")
