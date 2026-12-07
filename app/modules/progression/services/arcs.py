from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.progression.models.medals import CampaignJournal
from app.modules.progression.repositories.economy import wallet_lock
from app.modules.progression.schemas.arcs import ArcChoice, ArcView

CHAPTERS = {
    "asta": ("chains", "exam", "saussy", "dungeon"),
    "yuno": ("night", "candidate", "place", "dungeon"),
}
MATCH_SETTINGS = ((2, "easy"), (2, "easy"), (3, "medium"), (3, "hard"))


async def arc_view(db: AsyncSession, player: UUID) -> ArcView:
    row = await db.get(CampaignJournal, player)
    return ArcView(
        starter=row.starter if row else None,
        active=row.active if row else None,
        cleared={hero: getattr(row, hero, 0) for hero in CHAPTERS},
    )


async def begin_arc(
    db: AsyncSession, player: UUID, choice: ArcChoice, seats: int, level: str
) -> None:
    await wallet_lock(db, player)
    row = await db.get(CampaignJournal, player)
    chapters = CHAPTERS[choice.hero]
    if choice.chapter not in chapters:
        raise AppError(422, "unknown_chapter", "Choose a campaign chapter.")
    index = chapters.index(choice.chapter)
    if MATCH_SETTINGS[index] != (seats, level):
        raise AppError(422, "chapter_settings", "Use this chapter's match settings.")
    if (
        row
        and choice.hero != row.starter
        and getattr(row, row.starter) < len(CHAPTERS[row.starter])
    ):
        raise AppError(409, "arc_locked", "Finish your first character arc.")
    if index > getattr(row, choice.hero, 0):
        raise AppError(409, "chapter_locked", "Clear the previous chapter first.")
    if not row:
        db.add(
            CampaignJournal(
                player_id=player,
                starter=choice.hero,
                active=choice.hero,
                asta=0,
                yuno=0,
            )
        )
    else:
        row.active = choice.hero


async def clear_arc(db: AsyncSession, player: UUID, choice: ArcChoice) -> None:
    await wallet_lock(db, player)
    row = await db.get(CampaignJournal, player)
    if row:
        index = CHAPTERS[choice.hero].index(choice.chapter)
        if getattr(row, choice.hero) == index:
            setattr(row, choice.hero, index + 1)
