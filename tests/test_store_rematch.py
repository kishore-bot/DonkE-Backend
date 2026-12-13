import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from test_multiplayer import prepare_match, ready_room
from test_online import client as client  # noqa: PLC0414
from test_online import headers, profile, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.modules.matches.models.match_player import MatchPlayer
from app.modules.matches.models.match_record import MatchRecord
from app.modules.matches.schemas.results import MatchReplay
from app.modules.matches.schemas.state import GameSeat
from app.modules.matches.services.match import MatchService
from app.modules.progression.repositories.economy import wallet_lock

pytestmark = pytest.mark.integration

CREST_BACKS = {
    "cardback-crest-spade": 50,
    "cardback-crest-heart": 150,
    "cardback-crest-diamond": 150,
    "cardback-crest-club": 150,
}
DONKEY_EMOTES = [
    f"donkey-{name}:emote"
    for name in ("laugh", "cry", "angry", "thumbsup", "shock", "sleep", "cool", "gg")
]


def fund(settings, player: str, coins: int) -> None:
    async def run():
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            wallet = await wallet_lock(db, UUID(player))
            wallet.coins = coins

    asyncio.run(run())


def test_new_cosmetics_can_be_bought_and_owned(client, settings):
    tokens = sign_in(client)
    auth = headers(tokens)
    me = profile(client, tokens)["id"]
    fund(settings, me, 5000)
    catalog = {
        item["sku"]: item
        for item in client.get("/api/v1/store/catalog", headers=auth).json()
    }
    for sku, price in CREST_BACKS.items():
        assert catalog[sku]["slot"] == "card_back" and catalog[sku]["price"] == price
    for sku in DONKEY_EMOTES:
        assert catalog[sku]["slot"] == "emote" and catalog[sku]["price"] == 60
    coins = 5000
    for sku, price in {**CREST_BACKS, **dict.fromkeys(DONKEY_EMOTES, 60)}.items():
        bought = client.post(f"/api/v1/store/{sku}/buy", headers=auth)
        assert bought.status_code == 200, bought.text
        coins -= price
        assert bought.json() == {"coins": coins}
        # Buying again restores without charging.
        assert client.post(f"/api/v1/store/{sku}/buy", headers=auth).json() == {
            "coins": coins
        }
    owned = client.get("/api/v1/store/inventory", headers=auth).json()
    assert set(CREST_BACKS) | set(DONKEY_EMOTES) <= set(owned)


def test_owned_donkey_emote_is_accepted_and_unowned_is_rejected(settings):
    config = settings.model_copy(update={"room_start_seconds": 0})
    with prepare_match(config) as client:
        tokens = [sign_in(client) for _ in range(2)]
        players = [headers(t) for t in tokens]
        fund(config, profile(client, tokens[0])["id"], 100)
        assert (
            client.post(
                "/api/v1/store/donkey-laugh:emote/buy", headers=players[0]
            ).status_code
            == 200
        )
        _, room_id = ready_room(client, players)

        async def start():
            async with open_platform(config) as platform:
                return await MatchService(platform).start(room_id)

        game = asyncio.run(start())
        with client.websocket_connect(
            f"/api/v1/games/{game}/ws", headers=players[0]
        ) as socket:
            socket.receive_json()
            socket.receive_json()
            for emote, kind in (
                ("donkey-laugh:emote", "feed"),
                ("donkey-cry:emote", "error"),
            ):
                socket.send_json({"action": "emote", "emote": emote})
                message = socket.receive_json()
                while message["type"] != kind:
                    message = socket.receive_json()
                if kind == "feed":
                    assert message["value"] == emote
                else:
                    assert message["code"] == "invalid_emote"


def finished_game(settings, players: list[str]) -> UUID:
    game_id = uuid4()
    seats = [
        GameSeat(player_id=UUID(p), display_name=f"P{i}", ready=True, bot=False)
        for i, p in enumerate(players)
    ]
    replay = MatchReplay(
        id=game_id,
        room_id=uuid4(),
        mode="classic",
        seats=seats,
        outcome={"reason": "donkey", "seat": 0},
        events=[],
    )

    async def run():
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            now = datetime.now(UTC)
            db.add(MatchRecord(id=game_id, replay=replay.model_dump(mode="json")))
            await db.flush()
            for seat, player in enumerate(players):
                db.add(
                    MatchPlayer(
                        game_id=game_id,
                        player_id=UUID(player),
                        seat=seat,
                        finished_at=now,
                        receipt=None,
                    )
                )

    asyncio.run(run())
    return game_id


def test_rematch_seats_the_same_humans_together(client, settings):
    first, second, stranger = (sign_in(client) for _ in range(3))
    ids = [profile(client, t)["id"] for t in (first, second)]
    game = finished_game(settings, ids)
    path = f"/api/v1/games/{game}/rematch"

    room = client.post(path, headers=headers(first))
    assert room.status_code == 200, room.text
    assert room.json()["capacity"] == 2 and room.json()["mode"] == "classic"
    assert [s["player_id"] for s in room.json()["seats"]] == [ids[0]]
    # Repeat call: same room, no second seat.
    again = client.post(path, headers=headers(first)).json()
    assert again["id"] == room.json()["id"] and len(again["seats"]) == 1

    joined = client.post(path, headers=headers(second)).json()
    assert joined["id"] == room.json()["id"]
    assert [s["player_id"] for s in joined["seats"]] == ids
    assert client.post(path, headers=headers(second)).json()["id"] == joined["id"]
    polled = client.get(f"/api/v1/rooms/{joined['id']}", headers=headers(first))
    assert len(polled.json()["seats"]) == 2

    refused = client.post(path, headers=headers(stranger))
    assert refused.status_code == 404
    assert (
        client.post(
            f"/api/v1/games/{uuid4()}/rematch", headers=headers(first)
        ).status_code
        == 404
    )
