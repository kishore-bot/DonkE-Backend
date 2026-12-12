"""Which season story chapters a player has cleared."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.progression.models.season_chapter_clear import SeasonChapterClear
from app.modules.progression.models.season_story_progress import SeasonStoryProgress
from app.modules.story.helpers.chapters import OPENING_CHAPTER


async def cleared_chapters(
    db: AsyncSession, season: UUID, player: UUID | None
) -> set[str]:
    if player is None:
        return set()
    cleared = set(
        await db.scalars(
            select(SeasonChapterClear.chapter_id).where(
                SeasonChapterClear.season_id == season,
                SeasonChapterClear.player_id == player,
            )
        )
    )
    # The opening chapter is recorded with the player's story progress.
    if await db.get(SeasonStoryProgress, (season, player)) is not None:
        cleared.add(OPENING_CHAPTER)
    return cleared
