"""Count online season points and record season finals.

Revision ID: 0005_season_finals
Revises: 0004_medal_events
"""

import sqlalchemy as sa
from alembic import op

revision = "0005_season_finals"
down_revision = "0004_medal_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "season_players",
        sa.Column("online_points", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_table(
        "finals_players",
        sa.Column(
            "season_id",
            sa.Uuid(),
            sa.ForeignKey("seasons.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "player_id",
            sa.Uuid(),
            sa.ForeignKey("players.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("played", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("score", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("firsts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("champion", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_table("finals_players")
    op.drop_column("season_players", "online_points")
