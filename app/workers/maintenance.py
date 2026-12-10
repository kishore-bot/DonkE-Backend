from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.platform import Platform
from app.modules.admin.repositories.admins import prune_expired as prune_admin_sessions
from app.modules.game.repositories.story import prune_expired as prune_story_duels
from app.modules.identity.repositories.sessions import (
    prune_expired as prune_player_sessions,
)
from app.modules.story.helpers.pack_assets import PACK_KEYS
from app.modules.story.models.season_media import SeasonMedia


async def prune_sessions(platform: Platform) -> None:
    now = datetime.now(UTC)
    async with platform.sessions.begin() as db:
        await prune_player_sessions(db, now)
        await prune_admin_sessions(db, now)
        await prune_story_duels(db, now)


ORPHAN_AGE = timedelta(hours=1)


async def sweep_media(platform: Platform) -> int:
    """Delete stored season objects that no media row or season pack references.

    An upload stores the object before its row commits, so a crash in between
    leaves an orphan. Objects younger than an hour are skipped so an upload in
    progress is never removed. Returns how many objects were deleted; keys
    that fail stay for the next run. Pack artwork in `PACK_KEYS` is uploaded
    out of band and referenced from code, so it is always kept."""
    storage = platform.storage
    if storage is None:
        return 0
    deleted = 0
    cutoff = datetime.now(UTC) - ORPHAN_AGE
    async for batch in storage.key_pages_before("seasons/", cutoff):
        async with platform.sessions() as db:
            known = set(
                await db.scalars(
                    select(SeasonMedia.object_key).where(
                        SeasonMedia.object_key.in_(batch)
                    )
                )
            )
        orphans = [key for key in batch if key not in known | PACK_KEYS]
        if orphans:
            failed = await storage.delete_many(orphans)
            deleted += len(orphans) - len(failed)
    return deleted
