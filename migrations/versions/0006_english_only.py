"""Make English the only player language.

Revision ID: 0006_english_only
Revises: 0005_season_finals
"""

from alembic import op

revision = "0006_english_only"
down_revision = "0005_season_finals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("players", "language", server_default="en")
    op.execute("UPDATE players SET language = 'en' WHERE language <> 'en'")


def downgrade() -> None:
    op.alter_column("players", "language", server_default="ml")
