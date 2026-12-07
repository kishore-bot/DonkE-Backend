"""Account medal event balances and idempotent ledger entries."""

import sqlalchemy as sa
from alembic import op

revision = "0004_medal_events"
down_revision = "0003_online_setup"
branch_labels = None
depends_on = None


def owner_columns():
    return [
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
    ]


def upgrade() -> None:
    op.create_table(
        "campaign_journals",
        sa.Column(
            "player_id",
            sa.Uuid(),
            sa.ForeignKey("players.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("starter", sa.String(20), nullable=False),
        sa.Column("active", sa.String(20), nullable=False),
        sa.Column("asta", sa.Integer(), nullable=False),
        sa.Column("yuno", sa.Integer(), nullable=False),
    )
    op.create_table(
        "medal_accounts",
        *owner_columns(),
        sa.Column("points", sa.Integer(), nullable=False),
        sa.Column("medals", sa.Integer(), nullable=False),
        sa.Column("character_id", sa.String(40)),
    )
    op.create_table(
        "medal_entries",
        *owner_columns(),
        sa.Column("reference", sa.String(100), primary_key=True),
        sa.Column("medals", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("campaign_journals")
    op.drop_table("medal_entries")
    op.drop_table("medal_accounts")
