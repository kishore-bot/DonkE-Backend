from uuid import UUID

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.modules.progression.schemas.arcs import Hero


class MedalAccount(Base):
    __tablename__ = "medal_accounts"
    season_id: Mapped[UUID] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), primary_key=True
    )
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    points: Mapped[int] = mapped_column(default=0)
    medals: Mapped[int] = mapped_column(default=0)
    character_id: Mapped[str | None] = mapped_column(String(40))


class MedalEntry(Base):
    __tablename__ = "medal_entries"
    season_id: Mapped[UUID] = mapped_column(
        ForeignKey("seasons.id", ondelete="CASCADE"), primary_key=True
    )
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    reference: Mapped[str] = mapped_column(String(100), primary_key=True)
    medals: Mapped[int]


class CampaignJournal(Base):
    __tablename__ = "campaign_journals"
    player_id: Mapped[UUID] = mapped_column(
        ForeignKey("players.id", ondelete="CASCADE"), primary_key=True
    )
    starter: Mapped[Hero] = mapped_column(String(20))
    active: Mapped[Hero] = mapped_column(String(20))
    asta: Mapped[int]
    yuno: Mapped[int]
