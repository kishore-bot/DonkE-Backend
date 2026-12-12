import asyncio
from datetime import UTC, datetime, time, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from test_match_season_results import advance_to_deadline
from test_online import TestGoogle, headers, profile, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.main import create_app
from app.modules.matches.services.match import MatchService
from app.modules.progression.helpers.finals import match_score
from app.modules.progression.models.season import Season
from app.modules.progression.models.season_chapter_clear import SeasonChapterClear
from app.modules.progression.models.season_player import SeasonPlayer
from app.modules.progression.models.season_story_progress import SeasonStoryProgress
from app.modules.progression.schemas.analytics import MatchAnalytics, SeatStats
from app.modules.progression.services import finals
from app.modules.progression.services.match_rewards import on_match
from app.modules.progression.services.seasons import close_season
from app.modules.story.helpers.chapters import CHAPTERS, OPENING_CHAPTER

PACK = "black-clover-s1"
CLOSED_FINALS = "finals_closed"


def test_scores_compare_exactly_across_table_sizes():
    assert [match_score(4, place) for place in (1, 2, 3, None)] == [6, 4, 2, 0]
    assert [match_score(3, place) for place in (1, 2, None)] == [6, 3, 0]
    assert [match_score(2, place) for place in (1, None)] == [6, 0]
    # Everyone escaped: the last one out still scores nothing.
    assert match_score(4, 4) == 0


def season_starting(days_ago: int) -> Season:
    start = datetime.combine(datetime.now(UTC).date(), time.min, UTC)
    start -= timedelta(days=days_ago)
    return Season(
        theme="Finals test",
        pack_key=PACK,
        starts_at=start,
        ends_at=start + timedelta(days=28),
    )


def run(config, work):
    async def go():
        async with open_platform(config) as platform:
            return await work(platform)

    return asyncio.run(go())


def add_season(config, season: Season) -> UUID:
    async def work(platform):
        async with platform.sessions.begin() as db:
            db.add(season)
            await db.flush()
            return season.id

    return run(config, work)


def remove_season(config, season_id: UUID) -> None:
    async def work(platform):
        async with platform.sessions.begin() as db:
            await db.execute(delete(Season).where(Season.id == season_id))

    run(config, work)


def qualify(config, season_id: UUID, *players: UUID) -> None:
    async def work(platform):
        async with platform.sessions.begin() as db:
            for player in players:
                db.add(
                    SeasonPlayer(
                        season_id=season_id,
                        player_id=player,
                        online_points=150,
                    )
                )
                db.add(
                    SeasonStoryProgress(
                        season_id=season_id,
                        player_id=player,
                        clear_game_id=uuid4(),
                    )
                )
                db.add_all(
                    SeasonChapterClear(
                        season_id=season_id,
                        player_id=player,
                        chapter_id=chapter.id,
                        game_id=uuid4(),
                    )
                    for chapter in CHAPTERS[PACK]
                    if chapter.id != OPENING_CHAPTER
                )

    run(config, work)


def analytics(*seats: tuple[UUID | None, int | None, bool]) -> MatchAnalytics:
    """One finished match from (player, place, forfeited) seats."""
    return MatchAnalytics(
        id=uuid4(),
        mode=None,
        outcome={"reason": "donkey"},
        total_plays=0,
        total_vettus=0,
        biggest_pile=None,
        seats=[
            SeatStats(
                seat=index,
                player_id=player,
                bot=player is None or forfeited,
                forfeited=forfeited,
                place=place,
            )
            for index, (player, place, forfeited) in enumerate(seats)
        ],
    )


@pytest.mark.integration
def test_finals_tables_admit_only_qualified_players_and_no_bots(settings):
    config = settings.model_copy(update={"room_start_seconds": 0})
    season_id = add_season(config, season_starting(25))
    try:
        app = create_app(config, TestGoogle())
        with TestClient(app, base_url="https://testserver") as client:
            tokens = [sign_in(client) for _ in range(3)]
            a, b, outsider = (headers(token) for token in tokens)
            ids = [UUID(profile(client, token)["id"]) for token in tokens]
            qualify(config, season_id, ids[0], ids[1])
            rooms = "/api/v1/rooms"
            table = {"capacity": 2, "finals": True}

            refused = client.post(rooms, headers=outsider, json=table)
            assert refused.status_code == 403, refused.text
            assert refused.json()["error"]["code"] == "finalists_only"
            too_big = {"capacity": 5, "finals": True}
            assert client.post(rooms, headers=a, json=too_big).status_code == 422

            created = client.post(rooms, headers=a, json=table)
            assert created.status_code == 201, created.text
            room = f"{rooms}/{created.json()['id']}"
            assert created.json()["finals"] is True
            assert client.post(room + "/join", headers=outsider).status_code == 403
            link = client.post(room + "/link", headers=a).json()
            by_link = f"/api/v1/invites/{link['code']}/join"
            refused = client.post(by_link, headers=outsider)
            assert refused.json()["error"]["code"] == "finalists_only"
            alone = client.put(room + "/ready", headers=a, json={"ready": True})
            assert alone.json()["status"] == "waiting"
            assert client.post(by_link, headers=b).status_code == 200
            full = client.put(room + "/ready", headers=b, json={"ready": True})
            assert full.json()["status"] == "ready"
            assert not any(seat["bot"] for seat in full.json()["seats"])

            async def play(platform):
                matches = MatchService(platform)
                game = await matches.start(UUID(created.json()["id"]))
                assert game is not None
                state = await matches.repo.get(game)
                assert state.admission.finals is True
                assert not any(seat.bot for seat in state.seats)
                await advance_to_deadline(matches, game)
                await matches.settle(game)

            run(config, play)
            view = client.get(f"/api/v1/seasons/{season_id}/finals", headers=a).json()
            assert view["open"] is True
            assert view["qualified"] is True
            assert (view["chapters_cleared"], view["chapters_total"]) == (26, 26)
            # A table of two people earns online points.
            assert view["online_points"] > view["online_target"] == 150
            assert [row["played"] for row in view["standings"]] == [1, 1]
            assert not any(row["ranked"] for row in view["standings"])
            outsider_view = client.get(
                f"/api/v1/seasons/{season_id}/finals", headers=outsider
            ).json()
            assert outsider_view["qualified"] is False
    finally:
        remove_season(config, season_id)


@pytest.mark.integration
def test_a_table_is_checked_again_when_it_starts(settings):
    config = settings.model_copy(update={"room_start_seconds": 0})
    season_id = add_season(config, season_starting(25))
    try:
        app = create_app(config, TestGoogle())
        with TestClient(app, base_url="https://testserver") as client:
            tokens = [sign_in(client) for _ in range(2)]
            a, b = (headers(token) for token in tokens)
            ids = [UUID(profile(client, token)["id"]) for token in tokens]
            qualify(config, season_id, *ids)
            created = client.post(
                "/api/v1/rooms", headers=a, json={"capacity": 2, "finals": True}
            ).json()
            room = f"/api/v1/rooms/{created['id']}"
            assert client.post(room + "/join", headers=b).status_code == 200
            for auth in (a, b):
                client.put(room + "/ready", headers=auth, json={"ready": True})

            async def start_after_disqualifying(platform):
                async with platform.sessions.begin() as db:
                    (await db.get(SeasonPlayer, (season_id, ids[1]))).online_points = 0
                matches = MatchService(platform)
                assert await matches.start(UUID(created["id"])) is None
                assert await matches.repo.room(UUID(created["id"])) is None

            run(config, start_after_disqualifying)
    finally:
        remove_season(config, season_id)


@pytest.mark.integration
def test_finals_are_closed_before_the_last_five_days(settings):
    season_id = add_season(settings, season_starting(10))
    try:
        app = create_app(settings, TestGoogle())
        with TestClient(app, base_url="https://testserver") as client:
            tokens = sign_in(client)
            qualify(settings, season_id, UUID(profile(client, tokens)["id"]))
            refused = client.post(
                "/api/v1/rooms",
                headers=headers(tokens),
                json={"capacity": 2, "finals": True},
            )
            assert refused.status_code == 409, refused.text
            assert refused.json()["error"]["code"] == CLOSED_FINALS
    finally:
        remove_season(settings, season_id)


@pytest.mark.integration
def test_the_title_goes_to_the_best_average_once(settings):
    season_id = add_season(settings, season_starting(40))
    try:
        app = create_app(settings, TestGoogle())
        with TestClient(app, base_url="https://testserver") as client:
            tokens = [sign_in(client) for _ in range(3)]
            champion, rival, _ = (
                UUID(profile(client, token)["id"]) for token in tokens
            )
            qualify(settings, season_id, champion, rival)

            async def finish(platform):
                async with platform.sessions.begin() as db:
                    for _ in range(5):
                        await finals.record_match(
                            db,
                            season_id,
                            analytics((champion, 1, False), (rival, None, False)),
                        )
                    # A bot finished first in the rival's seat: that scores nothing.
                    await finals.record_match(
                        db,
                        season_id,
                        analytics((champion, None, False), (rival, 1, True)),
                    )
                    # A lone human against a bot earns no online points.
                    season = await db.get(Season, season_id)
                    await on_match(
                        db,
                        analytics((champion, 1, False), (None, None, False)),
                        season,
                        season.ends_at - timedelta(hours=1),
                    )
                matches = MatchService(platform)
                for _ in range(2):
                    async with platform.sessions.begin() as db:
                        await close_season(
                            db, matches.repo, season_id, datetime.now(UTC)
                        )
                async with platform.sessions() as db:
                    progress = await db.get(SeasonPlayer, (season_id, champion))
                    assert progress.points > 0
                    assert progress.online_points == 150

            run(settings, finish)
            auth = headers(tokens[2])
            view = client.get(
                f"/api/v1/seasons/{season_id}/finals", headers=auth
            ).json()
            first, second = view["standings"]
            assert first["player_id"] == str(champion)
            assert (first["played"], first["firsts"], first["champion"]) == (6, 5, True)
            assert first["average"] == pytest.approx(5 / 6)
            assert (second["average"], second["champion"]) == (0, False)
            titles = client.get("/api/v1/seasons/champions", headers=auth).json()
            assert [
                (row["title"], row["player_id"])
                for row in titles
                if row["season_id"] == str(season_id)
            ] == [("Wizard King, Season 1", str(champion))]
    finally:
        remove_season(settings, season_id)
