import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fake_storage import MemoryStore
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import delete
from test_online import TestGoogle, headers, profile, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.main import create_app
from app.modules.progression.helpers.season_content import PACKS, pack_days
from app.modules.progression.models.season import Season
from app.modules.progression.models.season_day import SeasonDay
from app.modules.progression.models.season_player import SeasonPlayer
from app.modules.progression.schemas.seasons import SeasonCreate
from app.modules.progression.services import season_rewards
from app.modules.progression.services.seasons import create_season
from app.modules.story import dependencies as story_clock
from app.modules.story.helpers.chapters import CHAPTERS, OPENING_CHAPTER
from app.modules.story.helpers.pack_assets import PACK_ASSETS, rig_path

PACK = "black-clover-s1"
START = datetime(2066, 3, 1, tzinfo=UTC)


def test_the_story_is_one_chain_of_three_weekly_acts():
    chapters = CHAPTERS[PACK]
    acts = [chapter.act for chapter in chapters]
    assert acts == [1] * 8 + [2] * 6 + [3] * 12
    assert chapters[0].id == OPENING_CHAPTER
    assert [chapter.requires for chapter in chapters] == [
        None,
        *(chapter.id for chapter in chapters[:-1]),
    ]
    assert len({chapter.id for chapter in chapters}) == len(chapters)
    assert len({chapter.seed for chapter in chapters}) == len(chapters)
    assert {chapter.route for chapter in chapters} <= set(PACKS[PACK].routes)
    # Story alone must not finish the 300 point season road.
    assert sum(chapter.points for chapter in chapters) < 300


def test_every_duelist_has_a_shared_bucket_rig():
    for character in PACKS[PACK].cast:
        path = rig_path(PACK, character.id)
        assert path is not None
        *_, pack, _, asset_id = path.split("/")
        assert asset_id in PACK_ASSETS[pack]


def test_the_season_leaves_room_for_five_days_of_finals():
    assert pack_days(PACK) == 28
    assert pack_days("royal-trials-v1") == 21

    def season(days: int) -> SeasonCreate:
        return SeasonCreate(
            theme=PACK,
            pack_key=PACK,
            starts_at=START,
            ends_at=START + timedelta(days=days),
            reason="Test the season window",
        )

    season(28)
    with pytest.raises(ValidationError, match="28 days"):
        season(21)


@pytest.mark.integration
def test_the_first_clear_path_opens_one_chapter_at_a_time(settings, monkeypatch):
    now = START + timedelta(days=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(story_clock, "datetime", Clock)

    async def provision():
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            season = await create_season(
                db,
                SeasonCreate(
                    theme=PACK,
                    pack_key=PACK,
                    starts_at=START,
                    ends_at=START + timedelta(days=28),
                    reason="Test the story season",
                ),
            )
            return season.id

    async def clean(season):
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            await db.execute(delete(Season).where(Season.id == season))

    season = asyncio.run(provision())
    try:
        with TestClient(
            create_app(settings, TestGoogle(), storage=MemoryStore()),
            base_url="https://testserver",
        ) as client:
            player = headers(sign_in(client))
            chapters = client.get(
                f"/api/v1/seasons/{season}/story/chapters", headers=player
            ).json()
            assert [chapter["status"] for chapter in chapters[:2]] == [
                "ready",
                "prerequisite",
            ]
            assert chapters[-1]["status"] == "scheduled"

            def begin(chapter):
                return client.post(
                    "/api/v1/story/attempts",
                    headers=player,
                    json={"season_id": str(season), "chapter_id": chapter},
                )

            opening = begin(OPENING_CHAPTER)
            assert opening.status_code == 201, opening.text
            assert opening.json()["objective"]["route"] == "reef"
            assert begin("asta_exam").status_code == 409
    finally:
        asyncio.run(clean(season))


@pytest.mark.integration
def test_the_fourth_week_pays_the_fourth_streak_bonus(settings, monkeypatch):
    start = datetime(2067, 3, 1, tzinfo=UTC)
    now = start + timedelta(days=27)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(season_rewards, "datetime", Clock)

    async def provision(player):
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            season = await create_season(
                db,
                SeasonCreate(
                    theme=PACK,
                    pack_key=PACK,
                    starts_at=start,
                    ends_at=start + timedelta(days=28),
                    reason="Test the streak bonuses",
                ),
            )
            db.add(SeasonPlayer(season_id=season.id, player_id=player, points=0))
            db.add_all(
                SeasonDay(
                    season_id=season.id,
                    player_id=player,
                    day=start.date() + timedelta(days=week * 7 + day),
                )
                for week in range(4)
                for day in range(5)
            )
            return season.id

    async def clean(season):
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            await db.execute(delete(Season).where(Season.id == season))

    with TestClient(
        create_app(settings, TestGoogle(), storage=MemoryStore()),
        base_url="https://testserver",
    ) as client:
        tokens = sign_in(client)
        player = UUID(profile(client, tokens)["id"])
        season = asyncio.run(provision(player))
        try:
            inbox = client.get("/api/v1/seasons/rewards", headers=headers(tokens))
            bonuses = [
                g["key"] for g in inbox.json()[0]["gifts"] if g["kind"] == "bonus"
            ]
            assert bonuses == ["1", "2", "3", "4"]
            claim = f"/api/v1/seasons/{season}/bonus/4/claim"
            response = client.post(claim, headers=headers(tokens))
            assert response.json() == {"credited": True}, response.text
        finally:
            asyncio.run(clean(season))
