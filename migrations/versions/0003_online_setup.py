"""Save the player's online setup and current season character.

Revision ID: 0003_online_setup
Revises: 0002_season_expansion
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_online_setup"
down_revision = "0002_season_expansion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "players",
        sa.Column(
            "online_setup_required",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column("players", sa.Column("online_character_id", sa.String(40)))
    op.add_column("players", sa.Column("online_character_season_id", sa.Uuid()))


def downgrade() -> None:
    op.drop_column("players", "online_character_season_id")
    op.drop_column("players", "online_character_id")
    op.drop_column("players", "online_setup_required")
