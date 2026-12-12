from uuid import UUID

from sqlalchemy import ForeignKey, false
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class FinalsPlayer(Base):
    """A player's record in a season's finals."""

    __tablename__ = "finals_players"

    season_id: Mapped[UUID] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), primary_key=True
    )
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    played: Mapped[int] = mapped_column(server_default="0")
    # In sixths of a match win: see helpers/finals.py.
    score: Mapped[int] = mapped_column(server_default="0")
    firsts: Mapped[int] = mapped_column(server_default="0")
    champion: Mapped[bool] = mapped_column(server_default=false())
