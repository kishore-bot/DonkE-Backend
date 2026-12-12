import asyncio
import json

from test_online import client as client  # noqa: PLC0414
from test_online import headers, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.modules.lobby.schemas.rooms import Room


def choose(client, tokens, character):
    path = "/api/v1/auth/me/play-setup"
    setup = client.get(path, headers=headers(tokens)).json()
    saved = client.put(
        path,
        headers=headers(tokens),
        json={"character_id": character, "season_id": setup["season_id"]},
    )
    assert saved.status_code == 200, saved.text


def test_seats_show_each_players_character_and_follow_a_change(client):
    host, guest = sign_in(client), sign_in(client)
    choose(client, host, "yami")
    choose(client, guest, "noelle")
    created = client.post(
        "/api/v1/rooms", json={"capacity": 2}, headers=headers(host)
    ).json()
    assert [seat["character_id"] for seat in created["seats"]] == ["yami"]
    path = f"/api/v1/rooms/{created['id']}"
    joined = client.post(f"{path}/join", headers=headers(guest)).json()
    assert [seat["character_id"] for seat in joined["seats"]] == ["yami", "noelle"]

    choose(client, guest, "luck")
    room = client.get(path, headers=headers(host)).json()
    assert [seat["character_id"] for seat in room["seats"]] == ["yami", "luck"]
    assert room["revision"] > joined["revision"]


def test_matchmade_seats_carry_the_queued_character_and_bots_have_none(
    client, settings
):
    from app.modules.lobby.repositories.lobby import LobbyRepository
    from app.modules.lobby.services.lobby import LobbyService
    from app.workers.matchmaking import match_once

    players = [sign_in(client) for _ in range(2)]
    for tokens, character in zip(players, ("magna", "vanessa"), strict=True):
        choose(client, tokens, character)
        queued = client.post(
            "/api/v1/matchmaking/join", json={"mode": "ranked"}, headers=headers(tokens)
        )
        assert queued.json()["status"] == "queued"

    async def run_worker():
        async with open_platform(settings) as platform:
            return await match_once(
                LobbyService(LobbyRepository(platform.redis, settings))
            )

    assert asyncio.run(run_worker()) == 1
    status = client.get(
        "/api/v1/matchmaking/status", headers=headers(players[0])
    ).json()
    room = client.get(
        f"/api/v1/rooms/{status['room_id']}", headers=headers(players[0])
    ).json()
    humans = sorted(seat["character_id"] for seat in room["seats"] if not seat["bot"])
    assert humans == ["magna", "vanessa"]
    assert [seat["character_id"] for seat in room["seats"] if seat["bot"]] == [
        None,
        None,
    ]


def test_rooms_stored_without_the_field_still_load(client, settings):
    host = sign_in(client)
    created = client.post(
        "/api/v1/rooms", json={"capacity": 2}, headers=headers(host)
    ).json()

    async def strip():
        async with open_platform(settings) as platform:
            key = f"{settings.redis_prefix}:lobby:room:{created['id']}"
            stored = json.loads(await platform.redis.get(key))
            for seat in stored["seats"]:
                seat.pop("character_id", None)
            await platform.redis.set(key, json.dumps(stored), ex=300)

    asyncio.run(strip())
    room = client.get(f"/api/v1/rooms/{created['id']}", headers=headers(host))
    assert room.status_code == 200, room.text
    assert room.json()["seats"][0]["character_id"] is None
    assert (
        Room.model_validate(
            {
                "id": created["id"],
                "host_id": created["host_id"],
                "capacity": 2,
                "status": "waiting",
                "seats": [{"display_name": "Old", "ready": False, "bot": False}],
            }
        )
        .seats[0]
        .character_id
        is None
    )
