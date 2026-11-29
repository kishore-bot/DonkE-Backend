"""Start a playable season for the local Podman development stack."""

import asyncio
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.core.platform import open_platform
from app.modules.progression.models.season import Season
from app.modules.progression.schemas.seasons import SeasonCreate
from app.modules.progression.services.seasons import (
    active_season,
    create_season,
    lock_season_schedule,
)

TEST_PACKS = ("grimoire-awakening-v2", "skybound-voyage-v2")
SEASON_LENGTH = timedelta(days=21)


async def ensure_test_season(db: AsyncSession, now: datetime) -> str:
    await lock_season_schedule(db)
    current = await active_season(db, now)
    if current is not None:
        if current.pack_key is None:
            return (
                f"Kept the active season {current.theme}. Its window has no story pack."
            )
        return f"Kept the active season {current.theme} ({current.pack_key})."

    today = datetime.combine(now.astimezone(UTC).date(), time.min, UTC)
    earliest = today - timedelta(days=20)
    latest = today
    previous_end = await db.scalar(
        select(Season.ends_at)
        .where(Season.starts_at <= now)
        .order_by(Season.ends_at.desc())
        .limit(1)
    )
    if previous_end is not None:
        end = previous_end.astimezone(UTC)
        next_start = datetime.combine(end.date(), time.min, UTC)
        if next_start < end:
            next_start += timedelta(days=1)
        earliest = max(earliest, next_start)

    upcoming_start = await db.scalar(
        select(Season.starts_at)
        .where(Season.starts_at > now)
        .order_by(Season.starts_at)
        .limit(1)
    )
    if upcoming_start is not None:
        last_possible = upcoming_start.astimezone(UTC) - SEASON_LENGTH
        latest = min(latest, datetime.combine(last_possible.date(), time.min, UTC))

    if earliest > latest:
        return "The existing schedule has no 21-day window for an active test season."

    # Prefer Act 3 so the later chapters can be tested after their prerequisites.
    start = min(max(today - timedelta(days=14), earliest), latest)
    for pack_key in TEST_PACKS:
        try:
            season = await create_season(
                db,
                SeasonCreate(
                    theme="Local test season",
                    pack_key=pack_key,
                    starts_at=start,
                    ends_at=start + SEASON_LENGTH,
                    reason="Seed a local Podman test season",
                ),
            )
        except AppError as error:
            if error.code != "season_anime_repeated":
                raise
        else:
            season_day = (today - start).days + 1
            return f"Started {season.theme} ({pack_key}) on day {season_day}."

    return "The adjacent seasons use both available test packs. Kept the schedule."


async def run() -> None:
    async with open_platform(Settings()) as platform, platform.sessions.begin() as db:
        message = await ensure_test_season(db, datetime.now(UTC))
    print(message)


if __name__ == "__main__":
    asyncio.run(run())
