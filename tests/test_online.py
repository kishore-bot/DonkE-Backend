import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import AppError
from app.core.platform import open_platform
from app.main import create_app
from app.modules.admin.services.admin import AdminService
from app.modules.identity.schemas.profile import Profile
from app.modules.game.schemas.practice import PlayRequest
from app.modules.lobby.repositories.lobby import LobbyRepository
from app.modules.lobby.services.lobby import LobbyService, queue_for
from app.modules.matches.repositories.matches import MatchConflict
from app.modules.matches.services.match import MatchService
from app.workers.matchmaking import match_once

pytestmark = pytest.mark.integration


class TestGoogle:
    __test__ = False

    async def verify(self, token):
        return token


@pytest.fixture
def settings():
    postgres, redis = os.getenv("TEST_POSTGRES_DSN"), os.getenv("TEST_REDIS_DSN")
    if not postgres or not redis:
        pytest.skip("Set TEST_POSTGRES_DSN and TEST_REDIS_DSN to disposable stores")
    return Settings(
        postgres_dsn=postgres,
        redis_dsn=redis,
        auth_secret="synthetic-test-key-with-at-least-32-bytes",
        redis_prefix=f"test-{uuid4().hex}",
        bot_fill_seconds=0,
        room_start_seconds=20,
        hand_prep_seconds=0,
        # Most tests check theft detection; the retry window has its own test.
        refresh_reuse_grace_seconds=0,
    )


@pytest.fixture
def client(settings):
    with TestClient(
        create_app(settings, TestGoogle()), base_url="https://testserver"
    ) as client:
        yield client


def sign_in(client, subject=None, *, complete=True):
    response = client.post(
        "/api/v1/auth/google", json={"id_token": subject or uuid4().hex}
    )
    assert response.status_code == 200, response.text
    tokens = response.json()
    if complete:
        path = "/api/v1/auth/me/play-setup"
        setup = client.get(path, headers=headers(tokens)).json()
        if setup["display_name_required"]:
            saved = client.put(
                path,
                headers=headers(tokens),
                json={
                    "display_name": setup["display_name"],
                    "character_id": "asta",
                    "season_id": setup["season_id"],
                },
            )
            assert saved.status_code == 200, saved.text
    return tokens


def headers(tokens):
    return {"Authorization": "Bearer " + tokens["access_token"]}


def profile(client, tokens):
    response = client.get("/api/v1/auth/me", headers=headers(tokens))
    assert response.status_code == 200, response.text
    return response.json()


def test_new_account_requires_username_and_character_before_playing(client):
    tokens = sign_in(client, complete=False)
    auth = headers(tokens)
    path = "/api/v1/auth/me/play-setup"
    setup = client.get(path, headers=auth).json()
    assert setup["display_name_required"] is True
    assert setup["character_id"] is None
    for endpoint in ("/api/v1/rooms", "/api/v1/matchmaking/join"):
        rejected = client.post(endpoint, headers=auth, json={})
        assert rejected.status_code == 409
        assert rejected.json()["error"]["code"] == "online_setup_required"

    payload = {"season_id": setup["season_id"], "character_id": "mimosa"}
    assert client.put(path, headers=auth, json=payload).status_code == 422
    assert (
        client.put(
            path,
            headers=auth,
            json={**payload, "display_name": "Mira", "character_id": "missing"},
        ).status_code
        == 422
    )
    saved = client.put(path, headers=auth, json={**payload, "display_name": "  Mira  "})
    assert saved.status_code == 200, saved.text
    assert saved.json()["character_id"] == "mimosa"
    assert profile(client, tokens)["display_name"] == "Mira"
    assert client.post("/api/v1/rooms", headers=auth, json={}).status_code == 201


def test_identity_rotation_replay_and_independent_families(client):
    assert client.get("/ready").status_code == 200
    subject = uuid4().hex
    original, second_login = sign_in(client, subject), sign_in(client, subject)
    assert profile(client, original)["id"] == profile(client, second_login)["id"]
    updated = client.patch(
        "/api/v1/auth/me", json={"language": "ta"}, headers=headers(original)
    )
    assert updated.json()["language"] == "ta"

    response = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": original["refresh_token"]}
    )
    assert response.status_code == 200
    refreshed = response.json()
    assert refreshed["refresh_token"] != original["refresh_token"]

    replay = client.post(
        "/api/v1/auth/refresh", json={"refresh_token": original["refresh_token"]}
    )
    assert replay.status_code == 401
    assert client.get("/api/v1/auth/me", headers=headers(refreshed)).status_code == 401
    assert profile(client, second_login)["language"] == "ta"
    assert (
        client.post("/api/v1/auth/logout", headers=headers(second_login)).status_code
        == 204
    )
    assert (
        client.get("/api/v1/auth/me", headers=headers(second_login)).status_code == 401
    )


def test_concurrent_refresh_rotates_at_most_once(client):
    original = sign_in(client)
    payload = {"refresh_token": original["refresh_token"]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(
            pool.map(
                lambda _: client.post("/api/v1/auth/refresh", json=payload), range(2)
            )
        )
    assert sorted(item.status_code for item in outcomes) == [200, 401]
    winner = next(item.json() for item in outcomes if item.status_code == 200)
    assert client.get("/api/v1/auth/me", headers=headers(winner)).status_code == 401


def test_room_admission_ready_kick_and_host_transfer(client):
    host, guest, visitor = (headers(sign_in(client)) for _ in range(3))
    created = client.post("/api/v1/rooms", json={"capacity": 2}, headers=host)
    assert created.status_code == 201, created.text
    room = created.json()
    path = f"/api/v1/rooms/{room['id']}"
    assert client.get(path, headers=guest).status_code == 404
    assert client.post(f"{path}/join", headers=guest).status_code == 200
    assert client.post(f"{path}/join", headers=guest).status_code == 200
    assert (
        client.post(f"{path}/join", headers=visitor).json()["error"]["code"]
        == "room_full"
    )
    assert (
        client.post("/api/v1/matchmaking/join", json={}, headers=guest).status_code
        == 409
    )
    assert (
        client.delete(f"{path}/members/{room['host_id']}", headers=guest).status_code
        == 403
    )
    for player in (host, guest):
        ready = client.put(f"{path}/ready", json={"ready": True}, headers=player)
    assert ready.json()["status"] == "ready"
    guest_id = ready.json()["seats"][1]["player_id"]
    assert client.delete(f"{path}/members/{guest_id}", headers=host).status_code == 200
    assert client.get(path, headers=guest).status_code == 404
    assert client.post(f"{path}/join", headers=guest).status_code == 200
    assert client.post(f"{path}/leave", headers=host).status_code == 204
    assert client.post(f"{path}/leave", headers=host).status_code == 204
    assert client.get(path, headers=guest).json()["host_id"] == guest_id
    assert client.post(f"{path}/leave", headers=guest).status_code == 204
    assert client.get(path, headers=guest).status_code == 404


def test_queue_and_room_creation_have_one_winner(client):
    player = headers(sign_in(client))
    paths = ("/api/v1/rooms", "/api/v1/matchmaking/join")
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(
            pool.map(lambda path: client.post(path, json={}, headers=player), paths)
        )
    assert outcomes[0].status_code in {201, 409}
    assert outcomes[1].status_code in {200, 409}
    assert [item.status_code for item in outcomes].count(409) == 1


def test_worker_publishes_private_ranked_lobby_with_bots(client, settings):
    players = [headers(sign_in(client)) for _ in range(2)]
    visitor = headers(sign_in(client))
    for player in players:
        queued = client.post(
            "/api/v1/matchmaking/join", json={"mode": "ranked"}, headers=player
        )
        assert queued.json()["status"] == "queued"

    async def run_worker():
        async with open_platform(settings) as platform:
            return await match_once(
                LobbyService(LobbyRepository(platform.redis, settings))
            )

    assert asyncio.run(run_worker()) == 1
    first, second = (
        client.get("/api/v1/matchmaking/status", headers=player).json()
        for player in players
    )
    assert first == second
    assert first["status"] == "matched"
    path = f"/api/v1/rooms/{first['room_id']}"
    room = client.get(path, headers=players[0]).json()
    assert room["status"] == "waiting"
    assert room["mode"] == "ranked"
    assert sum(seat["bot"] for seat in room["seats"]) == 2
    assert client.post(f"{path}/join", headers=visitor).status_code == 404
    first_vote = client.put(
        f"{path}/ready", json={"ready": True}, headers=players[0]
    ).json()
    assert first_vote["status"] == "waiting"
    countdown = client.put(
        f"{path}/ready", json={"ready": True}, headers=players[1]
    ).json()
    assert countdown["status"] == "ready"
    assert countdown["start_at_ms"] - countdown["ready_locks_at_ms"] == 8000
    reset = client.put(
        f"{path}/ready", json={"ready": False}, headers=players[0]
    ).json()
    assert reset["status"] == "waiting" and reset["start_at_ms"] is None
    assert reset["accept_until_ms"] > reset["server_now_ms"]
    assert client.post(f"{path}/leave", headers=players[0]).status_code == 204
    assert (
        client.get("/api/v1/matchmaking/status", headers=players[1]).json()["status"]
        == "idle"
    )


def sample():
    return Profile(id=uuid4(), display_name="Test player", language="ml", mmr=1200)


@pytest.mark.parametrize("sweep_first", [True, False])
def test_expired_acceptance_requeues_ready_solo_without_splitting_party(
    settings, sweep_first
):
    async def scenario():
        async with open_platform(settings) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, settings))
            ready_player, no_show, party_lead, party_mate = [sample() for _ in range(4)]
            queued = await lobby.join_queue(ready_player, "classic")
            await lobby.join_queue(no_show, "classic")
            await lobby.join_party(uuid4(), [party_lead, party_mate])
            claim = await lobby.claim("classic", "classic")
            assert claim is not None
            room = await lobby.finalize(claim)
            assert room is not None and room.accept_until_ms is not None
            assert room.server_now_ms is not None
            assert 19_000 <= room.accept_until_ms - room.server_now_ms <= 20_000
            await lobby.room("ready", ready_player, room.id, ready=True)
            await lobby.room("ready", party_lead, room.id, ready=True)

            prefix = f"{settings.redis_prefix}:lobby"
            key = f"{prefix}:room:{room.id}"
            stored = json.loads(await platform.redis.get(key))
            stored["accept_until_ms"] = 1
            await platform.redis.set(key, json.dumps(stored))
            await platform.redis.zadd(f"{prefix}:rooms:acceptances", {str(room.id): 1})
            if sweep_first:
                assert await lobby.recover() == 1
            with pytest.raises(AppError, match="Room not found"):
                await lobby.room("ready", no_show, room.id, ready=True)
            assert await lobby.recover() == 0
            requeued = await lobby.queue_status(ready_player)
            assert requeued.status == "queued"
            assert requeued.enqueued_at_ms == queued.enqueued_at_ms
            for player in (no_show, party_lead, party_mate):
                assert (await lobby.queue_status(player)).status == "idle"

    asyncio.run(scenario())


def test_ready_lock_and_preparation_do_not_consume_the_first_turn(settings, client):
    config = settings.model_copy(update={"hand_prep_seconds": 20, "turn_seconds": 45})
    first, second = [
        Profile.model_validate(profile(client, sign_in(client))) for _ in range(2)
    ]

    async def scenario():
        async with open_platform(config) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, config))
            matches = MatchService(platform)
            room = await lobby.create_room(first, 2)
            await lobby.room("join_room", second, room.id)
            await lobby.room("ready", first, room.id, ready=True)
            room = await lobby.room("ready", second, room.id, ready=True)
            assert room.start_at_ms - room.ready_locks_at_ms == 8_000
            room_key = f"{config.redis_prefix}:lobby:room:{room.id}"
            persisted = await platform.redis.get(room_key)
            assert persisted
            lobby_state = json.loads(persisted)
            lobby_state["ready_locks_at_ms"] = await matches.repo.now_ms() - 1
            await platform.redis.set(room_key, json.dumps(lobby_state))
            with pytest.raises(AppError, match="countdown is locked"):
                await lobby.room("ready", first, room.id, ready=False)
            lobby_state["start_at_ms"] = lobby_state["ready_locks_at_ms"]
            await platform.redis.set(room_key, json.dumps(lobby_state))
            game_id = await matches.start(room.id)
            assert game_id
            state = await matches.load(game_id, first.id)
            assert state.prepare_until_ms == state.started_ms + 20_000
            assert state.turn is not None
            player = state.seats[state.turn].player_id
            assert player is not None
            first_hand = matches.view(state, first.id)
            second_hand = matches.view(state, second.id)
            assert first_hand.view.hand != second_hand.view.hand
            assert len(first_hand.view.hand) == len(second_hand.view.hand) == 26
            assert first_hand.view.turn is first_hand.turn_deadline_ms is None
            assert first_hand.view.legal_moves == []

            owner = "test-owner"
            await matches.repo.connect(game_id, player, owner)
            command = PlayRequest.model_validate(
                {
                    "card": {"suit": "Spades", "rank": "Ace"},
                    "request_id": str(uuid4()),
                    "expected_version": state.version,
                }
            )
            with pytest.raises(MatchConflict, match="hand_preparation"):
                await matches.play(game_id, player, owner, command)

            state.deadline_ms = state.prepare_until_ms = await matches.repo.now_ms() - 1
            await platform.redis.set(
                matches.repo.game_key("state", game_id), state.model_dump_json()
            )
            await matches.on_deadline(game_id)
            active = await matches.load(game_id, player)
            assert active.prepare_until_ms is None and active.turn_opened_ms is not None
            assert active.deadline_ms - active.turn_opened_ms == 45_000
            assert active.seats[active.turn].timeouts == 0
            assert matches.view(active, player).view.legal_moves == [command.card]

    asyncio.run(scenario())


def test_cancellation_and_rollback_preserve_new_membership_and_fifo(settings):
    async def scenario():
        async with open_platform(settings) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, settings))
            first, second = sample(), sample()
            timestamp = (await lobby.join_queue(first, "classic")).enqueued_at_ms
            await lobby.join_queue(second, "classic")
            claim = await lobby.claim("classic", "classic")
            assert claim is not None
            assert (await lobby.queue_status(first)).status == "matching"
            assert await lobby.finalize(replace(claim, owner=uuid4())) is None
            await lobby.rollback(claim)
            assert (await lobby.queue_status(first)).enqueued_at_ms == timestamp
            claim = await lobby.claim("classic", "classic")
            assert claim is not None
            assert (await lobby.cancel_queue(second)).status == "idle"
            other_room = await lobby.create_room(second, 4)
            assert await lobby.finalize(claim) is None
            assert (await lobby.queue_status(first)).enqueued_at_ms == timestamp
            assert (await lobby.queue_status(second)).room_id == other_room.id
            assert await lobby.recover() == 0

    asyncio.run(scenario())


def test_expired_claim_recovers_and_cannot_overwrite_new_owner(settings):
    settings = settings.model_copy(update={"claim_lease_seconds": 0.08})

    async def scenario():
        async with open_platform(settings) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, settings))
            player = sample()
            await lobby.join_queue(player, "classic")
            claim = await lobby.claim("classic", "classic")
            assert claim is not None
            await asyncio.sleep(0.12)
            assert await lobby.finalize(claim) is None
            assert await lobby.recover() == 1
            assert (await lobby.queue_status(player)).status == "queued"
            second = await lobby.claim("classic", "classic")
            assert second is not None
            await lobby.rollback(claim)
            assert (await lobby.finalize(second)) is not None

    asyncio.run(scenario())


def test_ranked_bands_and_bot_fill_window(settings):
    settings = settings.model_copy(update={"bot_fill_seconds": 1})

    async def scenario():
        async with open_platform(settings) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, settings))
            low = [sample() for _ in range(4)]
            high = sample().model_copy(update={"mmr": 4200})
            await lobby.join_queue(high, "ranked")
            assert await lobby.claim("ranked", queue_for("ranked", high.mmr)) is None
            for player in low:
                await lobby.join_queue(player, "ranked")
            claim = await lobby.claim("ranked", queue_for("ranked", 1200))
            assert claim is not None
            room = await lobby.finalize(claim)
            assert room is not None
            assert all(not seat.bot for seat in room.seats)
            assert {seat.player_id for seat in room.seats} == {
                player.id for player in low
            }
            await asyncio.sleep(1.05)
            claim = await lobby.claim("ranked", queue_for("ranked", high.mmr))
            assert claim is not None
            room = await lobby.finalize(claim)
            assert room is not None
            assert sum(seat.bot for seat in room.seats) == 3

    asyncio.run(scenario())


def test_admin_cookie_csrf_role_and_audit(client, settings):
    async def create_accounts():
        async with open_platform(settings) as platform:
            service = AdminService(platform)
            admin = await service.create_account(
                f"admin-{uuid4().hex[:10]}", "test-only-password", "admin", uuid4()
            )
            viewer = await service.create_account(
                f"viewer-{uuid4().hex[:10]}", "test-only-password", "viewer", uuid4()
            )
            return admin, viewer

    admin, viewer = asyncio.run(create_accounts())
    path = "/api/v1/admin/auth"
    assert (
        client.post(
            f"{path}/login", json={"username": viewer.username, "password": "wrong"}
        ).status_code
        == 401
    )
    result = client.post(
        f"{path}/login",
        json={"username": viewer.username, "password": "test-only-password"},
    )
    assert result.status_code == 200, result.text
    assert client.get("/api/v1/admin/audit").status_code == 403
    assert client.post(f"{path}/logout").json()["error"]["code"] == "csrf_required"
    csrf = {"X-CSRF-Token": result.json()["csrf_token"]}
    assert client.post(f"{path}/logout", headers=csrf).status_code == 204
    assert client.get(f"{path}/me").status_code == 401
    request_id = uuid4()
    result = client.post(
        f"{path}/login",
        json={"username": admin.username, "password": "test-only-password"},
        headers={"X-Request-ID": str(request_id)},
    )
    assert result.status_code == 200
    cookie = result.headers["set-cookie"].lower()
    assert cookie.startswith("__host-donke-admin=")
    assert all(flag in cookie for flag in ("secure", "httponly", "samesite=strict"))
    audit = client.get("/api/v1/admin/audit")
    assert audit.status_code == 200
    assert any(entry["request_id"] == str(request_id) for entry in audit.json())


@pytest.mark.parametrize(
    ("key", "dsn"),
    [
        ("redis_dsn", "redis://127.0.0.1:1/0"),
        ("postgres_dsn", "postgresql+asyncpg://donke@127.0.0.1:1/postgres"),
    ],
)
def test_ready_reports_unavailable_store_without_affecting_liveness(settings, key, dsn):
    config = Settings.model_validate({**settings.model_dump(), key: dsn})
    with TestClient(create_app(config)) as client:
        assert client.get("/healthz").status_code == 200
        response = client.get("/ready")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "store_unavailable"


def test_a_lost_refresh_response_can_be_retried_but_theft_still_revokes(settings):
    from datetime import UTC, datetime, timedelta

    from app.modules.identity.services import identity

    config = settings.model_copy(update={"refresh_reuse_grace_seconds": 20})
    with TestClient(
        create_app(config, TestGoogle()), base_url="https://testserver"
    ) as client:
        original = sign_in(client)
        payload = {"refresh_token": original["refresh_token"]}
        first = client.post("/api/v1/auth/refresh", json=payload)
        # The app never saw `first` (network dropped) and retries.
        retry = client.post("/api/v1/auth/refresh", json=payload)
        assert first.status_code == retry.status_code == 200
        assert (
            client.get("/api/v1/auth/me", headers=headers(retry.json())).status_code
            == 200
        )

        later = datetime.now(UTC) + timedelta(seconds=21)

        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                return later

        identity.datetime = Later
        try:
            stolen = client.post("/api/v1/auth/refresh", json=payload)
        finally:
            identity.datetime = datetime
        assert stolen.status_code == 401
        assert (
            client.get("/api/v1/auth/me", headers=headers(retry.json())).status_code
            == 401
        )


def test_a_grace_retry_supersedes_the_earlier_replacement(settings):
    from datetime import UTC, datetime, timedelta

    from app.modules.identity.services import identity

    config = settings.model_copy(update={"refresh_reuse_grace_seconds": 20})
    with TestClient(
        create_app(config, TestGoogle()), base_url="https://testserver"
    ) as client:
        original = sign_in(client)
        payload = {"refresh_token": original["refresh_token"]}
        legit = client.post("/api/v1/auth/refresh", json=payload).json()
        # A copy of the original replayed inside the window gets the only live chain.
        thief = client.post("/api/v1/auth/refresh", json=payload).json()

        later = datetime.now(UTC) + timedelta(seconds=21)

        class Later(datetime):
            @classmethod
            def now(cls, tz=None):
                return later

        identity.datetime = Later
        try:
            superseded = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": legit["refresh_token"]},
            )
            follow_up = client.post(
                "/api/v1/auth/refresh",
                json={"refresh_token": thief["refresh_token"]},
            )
        finally:
            identity.datetime = datetime
        assert superseded.status_code == 401
        assert follow_up.status_code == 401
        assert client.get("/api/v1/auth/me", headers=headers(thief)).status_code == 401


def test_empty_secrets_are_rejected_or_treated_as_unset():
    online = {
        "postgres_dsn": "postgresql+asyncpg://u:p@localhost/d",
        "redis_dsn": "redis://localhost:6379/0",
    }
    with pytest.raises(ValueError):
        Settings(_env_file=None, auth_secret="", **online)
    assert (
        Settings(
            _env_file=None, auth_secret="x" * 32, admin_totp_key="", **online
        ).admin_totp_key
        is None
    )
    with pytest.raises(ValueError):
        Settings(_env_file=None, auth_secret="x" * 32, admin_totp_key="short", **online)


def test_a_locked_phone_is_auto_played_without_losing_the_seat(settings, client):
    config = settings.model_copy(update={"turn_seconds": 45})
    first, second = [
        Profile.model_validate(profile(client, sign_in(client))) for _ in range(2)
    ]

    async def time_out(matches, game_id):
        state = await matches.load(game_id, first.id)
        state.deadline_ms = await matches.repo.now_ms() - 1
        await matches.platform.redis.set(
            matches.repo.game_key("state", game_id), state.model_dump_json()
        )
        await matches.on_deadline(game_id)
        return await matches.load(game_id, first.id)

    async def scenario():
        async with open_platform(config) as platform:
            lobby = LobbyService(LobbyRepository(platform.redis, config))
            matches = MatchService(platform)
            room = await lobby.create_room(first, 2)
            await lobby.room("join_room", second, room.id)
            await lobby.room("ready", first, room.id, ready=True)
            await lobby.room("ready", second, room.id, ready=True)
            room_key = f"{config.redis_prefix}:lobby:room:{room.id}"
            lobby_state = json.loads(await platform.redis.get(room_key))
            lobby_state["ready_locks_at_ms"] = lobby_state["start_at_ms"] = (
                await matches.repo.now_ms() - 1
            )
            await platform.redis.set(room_key, json.dumps(lobby_state))
            game_id = await matches.start(room.id)
            for profile_ in (first, second):
                await matches.repo.connect(
                    game_id, profile_.id, "owner-" + str(profile_.id)
                )
                # Both phones lock: their connection leases lapse.
                await platform.redis.delete(
                    matches.repo.game_key("connection", f"{game_id}:{profile_.id}")
                )
            for _ in range(4):
                state = await time_out(matches, game_id)
            assert all(
                not seat.bot and seat.consecutive_timeouts == 0 for seat in state.seats
            )
            # Gone for longer than the grace: timeouts count again.
            for profile_ in (first, second):
                await platform.redis.set(
                    matches.repo.game_key("seen", f"{game_id}:{profile_.id}"), 0
                )
            for _ in range(6):
                state = await time_out(matches, game_id)
            assert any(seat.forfeited for seat in state.seats)

    asyncio.run(scenario())
