import asyncio
from uuid import UUID

import pytest
from test_multiplayer import prepare_match, ready_room
from test_online import client as client  # noqa: PLC0414
from test_online import headers, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.modules.matches.services.match import MatchService
from app.modules.progression.helpers.season_content import HEROES, PACKS

pytestmark = pytest.mark.integration

SETUP = "/api/v1/auth/me/play-setup"
EXPECTED = {
    "spade-shadow": ("Spade Shadow", "Shadow grimoire knight"),
    "heart-flame": ("Heart Flame", "Flame duelist"),
    "diamond-crystal": ("Diamond Crystal", "Crystal mage"),
    "club-thorn": ("Club Thorn", "Thorn ranger"),
}


def test_roster_lists_the_free_heroes_and_leaves_packs_alone(client):
    tokens = sign_in(client, complete=False)
    setup = client.get(SETUP, headers=headers(tokens)).json()
    cast = {item["id"]: item for item in setup["season_cast"]}
    for hero_id, (name, title) in EXPECTED.items():
        assert cast[hero_id]["name"] == name
        assert cast[hero_id]["title"] == title
        assert cast[hero_id]["free"] is True
    assert all(
        hero.id not in {item.id for item in pack.cast}
        for pack in PACKS.values()
        for hero in HEROES
    )


def test_a_fresh_account_can_select_every_hero(client):
    for hero_id in EXPECTED:
        tokens = sign_in(client, complete=False)
        setup = client.get(SETUP, headers=headers(tokens)).json()
        saved = client.put(
            SETUP,
            headers=headers(tokens),
            json={
                "display_name": "Hero Fan",
                "character_id": hero_id,
                "season_id": setup["season_id"],
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["character_id"] == hero_id


def test_seats_carry_the_hero_name(settings):
    config = settings.model_copy(update={"room_start_seconds": 0})
    with prepare_match(config) as client:
        tokens = [sign_in(client), sign_in(client)]
        auth = [headers(token) for token in tokens]
        for session, hero_id in zip(auth, ("heart-flame", "club-thorn"), strict=True):
            setup = client.get(SETUP, headers=session).json()
            saved = client.put(
                SETUP,
                headers=session,
                json={"character_id": hero_id, "season_id": setup["season_id"]},
            )
            assert saved.status_code == 200, saved.text
        _, room_id = ready_room(client, auth)

        async def start():
            async with open_platform(config) as platform:
                matches = MatchService(platform)
                game_id = await matches.start(UUID(str(room_id)))
                assert game_id is not None
                return (await matches.repo.get(game_id)).seats

        seats = asyncio.run(start())
        assert [(seat.character_id, seat.character_name) for seat in seats] == [
            ("heart-flame", "Heart Flame"),
            ("club-thorn", "Club Thorn"),
        ]
