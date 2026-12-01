import asyncio
import os
import stat
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import delete, select, text
from test_online import client as client  # noqa: PLC0414
from test_online import profile, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.config import Settings
from app.core.errors import AppError
from app.core.platform import Platform, open_platform
from app.core.schema import check_storage_ready, has_required_schema
from app.modules.identity.schemas.profile import Profile
from app.modules.lobby.repositories.lobby import LobbyRepository
from app.modules.lobby.services.lobby import LobbyService
from app.modules.matches.repositories.history import read_replay
from app.modules.matches.services.match import MatchService
from app.modules.progression.models.season import Season
from app.modules.progression.services.seasons import lock_season_schedule
from app.modules.progression.services.store import StoreService
from app.workers import matchmaking
from scripts.demo_smoke import SmokeFailure, cleanup_room, websocket_base
from scripts.seed_demo import (
    DEMO_SUBJECTS,
    SEEDS,
    DemoSession,
    DemoSessions,
    replay_id,
    seed,
    sessions,
    write_sessions,
)


def test_alembic_starts_with_the_initial_schema():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    assert ScriptDirectory.from_config(config).get_bases() == ["0001_initial"]


def test_readiness_checks_required_schema_before_redis():
    async def check():
        engine = MagicMock()
        connection = engine.connect.return_value.__aenter__.return_value
        connection.run_sync = AsyncMock(return_value=False)
        redis = AsyncMock()
        platform = Platform(Settings(_env_file=None), engine, MagicMock(), redis)
        with pytest.raises(AppError) as captured:
            await check_storage_ready(platform)
        assert captured.value.code == "schema_mismatch"
        assert captured.value.status == 503
        redis.ping.assert_not_awaited()
        connection.run_sync.assert_awaited_once_with(has_required_schema)
        connection.run_sync.return_value = True
        await check_storage_ready(platform)
        redis.ping.assert_awaited_once()

    asyncio.run(check())


@pytest.mark.integration
def test_expanded_schema_keeps_existing_release_ready(settings):
    async def check():
        async with open_platform(settings) as platform, platform.engine.connect() as db:
            transaction = await db.begin()
            try:
                await db.execute(
                    text("ALTER TABLE rule_embeddings ADD COLUMN details text")
                )
                assert await db.run_sync(has_required_schema)
                await db.execute(
                    text(
                        "ALTER TABLE rule_embeddings ADD COLUMN required integer NOT NULL DEFAULT 0"
                    )
                )
                assert await db.run_sync(has_required_schema)
                await db.execute(
                    text(
                        "ALTER TABLE rule_embeddings ALTER COLUMN required DROP DEFAULT"
                    )
                )
                assert not await db.run_sync(has_required_schema)
                await db.execute(
                    text("ALTER TABLE rule_embeddings DROP COLUMN required")
                )
                await db.execute(
                    text("ALTER TABLE rule_embeddings DROP COLUMN vector_json")
                )
                assert not await db.run_sync(has_required_schema)
            finally:
                await transaction.rollback()

    asyncio.run(check())


@pytest.fixture
def demo_settings(settings):
    demo = settings.model_copy(update={"demo_mode": True})

    async def existing_seasons():
        async with open_platform(demo) as platform, platform.sessions() as db:
            return list(await db.scalars(select(Season.id)))

    async def cleanup(existing):
        async with open_platform(demo) as platform, platform.sessions.begin() as db:
            await db.execute(
                delete(Season).where(
                    Season.theme == "Monsoon Demo", Season.id.not_in(existing)
                )
            )

    existing = asyncio.run(existing_seasons())
    try:
        yield demo
    finally:
        asyncio.run(cleanup(existing))


def test_demo_tokens_require_loopback_or_encryption():
    assert websocket_base("https://dev.example.com") == "wss://dev.example.com"
    assert websocket_base("http://127.0.0.1:8000/") == "ws://127.0.0.1:8000"
    with pytest.raises(SmokeFailure, match="Use HTTPS"):
        websocket_base("http://dev.example.com")


def test_smoke_cleanup_releases_both_waiting_seats():
    async def check():
        http = AsyncMock()
        http.post.return_value.status_code = 204
        room = uuid4()
        players = (
            DemoSession(player_id=uuid4(), access_token="synthetic-host"),
            DemoSession(player_id=uuid4(), access_token="synthetic-guest"),
        )
        await cleanup_room(http, "ws://127.0.0.1", room, players)
        assert http.post.await_count == 2
        assert all(
            call.args == (f"/api/v1/rooms/{room}/leave",)
            for call in http.post.await_args_list
        )

    asyncio.run(check())


@pytest.mark.integration
def test_demo_seed_is_guarded_and_idempotent(settings, demo_settings, tmp_path):
    async def check():
        async with open_platform(settings) as platform:
            with pytest.raises(AppError) as captured:
                await seed(platform)
            assert captured.value.code == "demo_disabled"

        async with open_platform(demo_settings) as platform:
            async with platform.sessions.begin() as db:
                db.add(
                    Season(
                        theme="Monsoon Demo",
                        starts_at=datetime(2010, 1, 1, tzinfo=UTC),
                        ends_at=datetime(2010, 2, 1, tzinfo=UTC),
                        closed_at=datetime(2010, 2, 2, tzinfo=UTC),
                    )
                )
            first = await seed(platform)
            async with platform.sessions() as db:
                now = datetime.now(UTC)
                assert await db.scalar(
                    select(Season.id).where(
                        Season.starts_at <= now, Season.ends_at > now
                    )
                )
            wallet = StoreService(platform)
            first_coins = [await wallet.balance(profile.id) for profile in first]
            assert all(total >= len(SEEDS) * 10 for total in first_coins)
            second = await seed(platform)
            assert first == second
            assert [
                await wallet.balance(profile.id) for profile in second
            ] == first_coins
            assert [profile.display_name for profile in first] == [
                row[1] for row in DEMO_SUBJECTS
            ]
            replay = await read_replay(platform, replay_id(SEEDS[0]), first[0].id)
            assert replay.events[-1].events[-1]["event"] == "game_finished"
            data = await sessions(platform, first)
            private = tmp_path / "demo-sessions.json"
            write_sessions(private, data)
            assert stat.S_IMODE(private.stat().st_mode) == 0o600
            assert DemoSessions.model_validate_json(private.read_bytes()) == data
            with pytest.raises(FileExistsError):
                write_sessions(private, data)

    asyncio.run(check())


def test_matchmaking_survives_store_disconnects(monkeypatch):
    platform = MagicMock()
    platform.settings = Settings(_env_file=None, matchmaking_poll_seconds=0.001)

    async def check():
        stop = asyncio.Event()
        poll = AsyncMock(side_effect=[ConnectionRefusedError, 0])

        async def match(lobby):
            result = await poll(lobby)
            stop.set()
            return result

        worker = MagicMock()
        worker.start_ready_rooms = AsyncMock()
        worker.settle_finished = AsyncMock()
        worker.repo.due = AsyncMock(return_value=[])
        worker.repo.now_ms = AsyncMock(return_value=0)
        worker.platform = platform
        platform.redis.set = AsyncMock()
        monkeypatch.setattr(matchmaking, "match_once", match)
        monkeypatch.setattr(matchmaking, "MatchService", lambda _: worker)
        await asyncio.wait_for(matchmaking.run(platform, stop), timeout=1)
        assert poll.await_count == 2
        worker.start_ready_rooms.assert_awaited()
        worker.settle_finished.assert_awaited()
        platform.redis.set.assert_awaited()

    asyncio.run(check())


@pytest.mark.integration
def test_missing_game_releases_all_room_reservations(settings, client):
    host, guest = [
        Profile.model_validate(profile(client, sign_in(client))) for _ in range(2)
    ]

    async def check():
        config = settings.model_copy(update={"room_start_seconds": 0})
        async with open_platform(config) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, config))
            matches = MatchService(platform)
            room = await lobby.create_room(host, 2)
            await lobby.room("join_room", guest, room.id)
            for player in host, guest:
                await lobby.room("ready", player, room.id, ready=True)
            game = await matches.start(room.id)
            assert game is not None
            assert (await lobby.queue_status(guest)).room_id == room.id
            pending = matches.repo.game_key("index", "settlement")
            deferred = matches.repo.game_key("index", "deferred_finishes")
            await platform.redis.zadd(pending, {str(game): 1})
            await platform.redis.zadd(deferred, {str(game): 1})

            await platform.redis.delete(matches.repo.game_key("state", game))
            assert (await lobby.queue_status(host)).status == "idle"
            assert (await lobby.queue_status(guest)).status == "idle"
            for key in (matches.repo.game_key("index", "turns"), pending, deferred):
                assert await platform.redis.zscore(key, str(game)) is None
            replacement = await lobby.create_room(guest, 2)
            assert replacement.id != room.id
            await lobby.leave_room(guest, replacement.id)

    asyncio.run(check())


@pytest.mark.parametrize("init_code", [0, 7])
def test_podman_launcher_pins_provider_and_waits_for_schema_initialization(
    tmp_path, init_code
):
    log = tmp_path / "commands"
    provider = tmp_path / "podman-compose"
    provider.write_text(
        '#!/bin/sh\nprintf "provider %s\n" "$*" >> "$PODMAN_TEST_LOG"\n',
        encoding="utf-8",
    )
    podman = tmp_path / "podman"
    podman.write_text(
        '#!/bin/sh\nprintf "podman %s %s\n" "$PODMAN_COMPOSE_PROVIDER" "$*" >> "$PODMAN_TEST_LOG"\n'
        'case " $* " in *" run --rm -T db-init "*) exit "$PODMAN_TEST_INIT_CODE";; esac\n',
        encoding="utf-8",
    )
    for command in (podman, provider):
        command.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PODMAN_COMPOSE_PROVIDER": "unexpected-provider",
        "PODMAN_TEST_LOG": str(log),
        "PODMAN_TEST_INIT_CODE": str(init_code),
    }
    source = Path(__file__).resolve().parents[1] / "scripts/podman-dev.sh"
    launcher = tmp_path / "scripts/podman-dev.sh"
    launcher.parent.mkdir()
    launcher.write_bytes(source.read_bytes())
    (tmp_path / ".env").touch()
    (tmp_path / ".env.dev").touch()
    result = subprocess.run(["bash", str(launcher), "up"], env=env, check=False)
    assert result.returncode == init_code
    commands = log.read_text().splitlines()
    assert commands[0] == "provider --env-file .env.dev --file compose.yml config"
    assert all(
        "--env-file .env.dev" in line
        for line in commands
        if line.startswith(f"podman {provider} ") and "--file compose.yml" in line
    )
    assert all(line.startswith(f"podman {provider} ") for line in commands[1:])
    stores = next(
        i
        for i, line in enumerate(commands)
        if line.endswith("up -d postgres redis objects")
    )
    schema_init = next(
        i for i, line in enumerate(commands) if line.endswith("run --rm -T db-init")
    )
    assert stores < schema_init
    assert any("pg_isready" in line for line in commands[stores:schema_init])
    assert any("redis-cli ping" in line for line in commands[stores:schema_init])
    assert any(
        line.endswith("run --rm -T objects-init") for line in commands[schema_init:]
    ) == (init_code == 0)
    assert any(
        line.endswith("up -d app matchmaking jobs scheduler voice")
        for line in commands[schema_init:]
    ) == (init_code == 0)


@pytest.mark.integration
def test_demo_seed_waits_for_the_season_schedule_lock(demo_settings):
    async def check():
        async with open_platform(demo_settings) as platform:
            async with platform.sessions.begin() as holder:
                await lock_season_schedule(holder)
                seeding = asyncio.create_task(seed(platform))
                done, _ = await asyncio.wait({seeding}, timeout=2)
                assert not done, "seeding ran beside a season change"
            assert await asyncio.wait_for(seeding, timeout=60)

    asyncio.run(check())
