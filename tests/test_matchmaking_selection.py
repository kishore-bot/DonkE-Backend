import asyncio
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from test_online import TestGoogle, headers, profile, sign_in
from test_online import client as client  # noqa: PLC0414
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.main import create_app
from app.modules.identity.schemas.profile import Profile
from app.modules.lobby.helpers.selection import choose
from app.modules.lobby.repositories.lobby import LobbyRepository
from app.modules.lobby.services.lobby import LobbyService
from app.workers.matchmaking import DatabaseFacts, match_once


def entry(player, waited_ms, party=None):
    return {"player_id": str(player), "since": 100_000 - waited_ms, "party": party}


def test_tables_follow_hidden_skill_and_wait_for_humans_before_bots():
    strong = [uuid4() for _ in range(4)]
    weak = [uuid4() for _ in range(4)]
    skills = {**dict.fromkeys(strong, 40.0), **dict.fromkeys(weak, 15.0)}
    queue = [entry(p, 5_000 - i) for i, p in enumerate(strong + weak)]
    table = choose(queue, 100_000, skills, [], 4, bot_wait_seconds=10)
    assert table is not None and set(table) == {str(p) for p in strong}
    # Three humans and no long wait: keep waiting rather than add a bot.
    early = [entry(p, 2_000) for p in strong[:3]]
    assert choose(early, 100_000, skills, [], 4, bot_wait_seconds=10) is None
    late = [entry(p, 12_000) for p in strong[:3]]
    assert choose(late, 100_000, skills, [], 4, bot_wait_seconds=10) is not None


def test_players_who_blocked_each_other_never_share_a_table():
    players = [uuid4() for _ in range(5)]
    queue = [entry(p, 9_000 - i) for i, p in enumerate(players)]
    avoid = [(str(players[0]), str(players[1]))]
    table = choose(queue, 100_000, {}, avoid, 4, bot_wait_seconds=60)
    assert table is not None and str(players[0]) in table
    assert str(players[1]) not in table and len(table) == 4


def party(waited_ms, size):
    group = uuid4().hex
    return [entry(uuid4(), waited_ms, group) for _ in range(size)]


def ids(entries):
    return [row["player_id"] for row in entries]


def test_a_full_party_forms_its_own_table():
    four = party(0, 4)
    assert choose(four, 100_000, {}, [], 4, bot_wait_seconds=10) == ids(four)


def test_a_party_without_a_table_does_not_block_the_queue():
    three, first, second = party(20_000, 3), party(5_000, 2), party(4_000, 2)
    table = choose(three + first + second, 100_000, {}, [], 4, bot_wait_seconds=60)
    assert table == ids(first + second)


@pytest.mark.parametrize("size", [2, 3])
def test_a_party_with_nobody_to_join_takes_bots_after_the_wait(size):
    assert choose(party(9_000, size), 100_000, {}, [], 4, bot_wait_seconds=10) is None
    waited = party(10_000, size)
    assert choose(waited, 100_000, {}, [], 4, bot_wait_seconds=10) == ids(waited)


@pytest.mark.integration
@pytest.mark.parametrize("expired", [32, 300])
def test_expired_entries_leave_the_queue(settings, expired):
    config = settings.model_copy(update={"bot_fill_seconds": 60})

    async def run():
        async with open_platform(config) as platform:
            repository = LobbyRepository(platform.redis, config)
            lobby = LobbyService(repository, DatabaseFacts(platform))

            async def enqueue(count):
                players = [str(uuid4()) for _ in range(count)]
                for player in players:
                    await repository.execute(
                        "enqueue",
                        player=player,
                        name="Player",
                        mode="classic",
                        queue="classic",
                    )
                return players

            # Dropping the membership key is what its expiry does.
            for player in await enqueue(expired):
                await platform.redis.delete(f"{repository.prefix}:member:{player}")
            await enqueue(4)
            # A backlog beyond one read is cleared by the following polls.
            created = [await match_once(lobby) for _ in range(2)]
            queue = f"{repository.prefix}:queue:classic"
            return sum(created), await platform.redis.zcard(queue)

    assert asyncio.run(run()) == (1, 0)


@pytest.mark.integration
def test_worker_seats_a_full_party(settings):
    config = settings.model_copy(update={"bot_fill_seconds": 60})
    with TestClient(
        create_app(config, TestGoogle()), base_url="https://testserver"
    ) as client:
        tokens = [sign_in(client) for _ in range(4)]
        roster = [Profile.model_validate(profile(client, token)) for token in tokens]

        async def run():
            async with open_platform(config) as platform:
                lobby = LobbyService(
                    LobbyRepository(platform.redis, config), DatabaseFacts(platform)
                )
                await lobby.join_party(uuid4(), roster)
                return await match_once(lobby)

        assert asyncio.run(run()) == 1
        rooms = set()
        for token in tokens:
            status = client.get(
                "/api/v1/matchmaking/status", headers=headers(token)
            ).json()
            assert status["status"] == "matched"
            rooms.add(status["room_id"])
        assert len(rooms) == 1


@pytest.mark.integration
@pytest.mark.parametrize("size", [2, 3])
def test_worker_fills_a_lone_party_with_bots(settings, size):
    # The fixture allows bots at once.
    with TestClient(
        create_app(settings, TestGoogle()), base_url="https://testserver"
    ) as client:
        tokens = [sign_in(client) for _ in range(size)]
        roster = [Profile.model_validate(profile(client, token)) for token in tokens]

        async def run():
            async with open_platform(settings) as platform:
                lobby = LobbyService(
                    LobbyRepository(platform.redis, settings), DatabaseFacts(platform)
                )
                await lobby.join_party(uuid4(), roster)
                return await match_once(lobby)

        assert asyncio.run(run()) == 1
        status = client.get(
            "/api/v1/matchmaking/status", headers=headers(tokens[0])
        ).json()
        room = client.get(
            f"/api/v1/rooms/{status['room_id']}", headers=headers(tokens[0])
        ).json()
        assert [seat["bot"] for seat in room["seats"]] == [False] * size + [True] * (
            4 - size
        )
        assert {seat["player_id"] for seat in room["seats"][:size]} == {
            str(player.id) for player in roster
        }


@pytest.mark.integration
def test_worker_claims_exactly_the_selected_table(settings):
    config = settings.model_copy(update={"bot_fill_seconds": 60})
    with TestClient(
        create_app(config, TestGoogle()), base_url="https://testserver"
    ) as client:
        tokens = [sign_in(client) for _ in range(5)]
        ids = [profile(client, token)["id"] for token in tokens]
        # The first two in queue order have blocked each other.
        assert (
            client.post(
                f"/api/v1/blocks/{ids[1]}", headers=headers(tokens[0])
            ).status_code
            == 204
        )
        for token in tokens:
            joined = client.post(
                "/api/v1/matchmaking/join", headers=headers(token), json={}
            )
            assert joined.status_code == 200, joined.text

        async def run():
            async with open_platform(config) as platform:
                lobby = LobbyService(
                    LobbyRepository(platform.redis, config), DatabaseFacts(platform)
                )
                return await match_once(lobby)

        assert asyncio.run(run()) == 1
        status = {
            pid: client.get("/api/v1/matchmaking/status", headers=headers(t)).json()[
                "status"
            ]
            for pid, t in zip(ids, tokens, strict=True)
        }
        seated = {pid for pid, state in status.items() if state != "queued"}
        assert len(seated) == 4 and ids[0] in seated and ids[1] not in seated
        assert UUID(ids[1]) and status[ids[1]] == "queued"


@pytest.mark.integration
def test_a_search_in_progress_reports_the_server_clock(client):
    auth = headers(sign_in(client))
    joined = client.post("/api/v1/matchmaking/join", headers=auth, json={}).json()
    status = client.get("/api/v1/matchmaking/status", headers=auth).json()
    assert joined["enqueued_at_ms"] <= joined["server_now_ms"]
    assert joined["server_now_ms"] <= status["server_now_ms"]
    cancelled = client.post("/api/v1/matchmaking/cancel", headers=auth).json()
    assert cancelled["status"] == "idle" and cancelled["server_now_ms"] is None
