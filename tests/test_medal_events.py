import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from test_online import client as client  # noqa: PLC0414
from test_online import headers, sign_in
from test_online import settings as settings  # noqa: PLC0414
from test_practice import command

from app.core.platform import open_platform
from app.modules.progression.models.season import Season
from app.modules.progression.services.medals import exchange_expired, record_game

pytestmark = pytest.mark.integration


def test_medal_event_full_game_arc_and_shop(client, settings):
    event = uuid4()
    now = datetime.now(UTC)

    async def schedule():
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            db.add(
                Season(
                    id=event,
                    theme="Medal test",
                    pack_key="grimoire-awakening-v1",
                    starts_at=now - timedelta(days=1),
                    ends_at=now + timedelta(days=1),
                )
            )

    asyncio.run(schedule())
    auth = headers(sign_in(client))
    player = UUID(client.get("/api/v1/auth/me", headers=auth).json()["id"])
    base = "/api/v1"
    shop = f"{base}/events/{event}/offers"

    def status():
        r = client.get(base + "/events/medals", headers=auth)
        assert r.status_code == 200, r.text
        return r.json()[0]

    def purchase(sku):
        return client.post(f"{shop}/{sku}/redeem", headers=auth)

    def start(hero, chapter):
        return client.post(
            base + "/practice",
            headers=auth,
            json={
                "seats": 2,
                "level": "easy",
                "arc": {"hero": hero, "chapter": chapter},
            },
        )

    assert purchase("purse").status_code == 409
    assert start("asta", "exam").status_code == 409
    match = start("yuno", "night")
    assert match.status_code == 201, match.text
    game = match.json()
    assert start("asta", "chains").status_code == 409
    path = f"{base}/practice/{game['game_id']}/plays"
    game_auth = {"Authorization": "Bearer " + game["access_token"]}
    view = game["view"]
    while view["outcome"] is None:
        move = command(view)
        response = client.post(path, headers=game_auth, json=move)
        assert response.status_code == 200, response.text
        view = response.json()["view"]
    assert client.post(path, headers=game_auth, json=move).status_code == 200
    assert status()["points"] == status()["medals"] == 1
    assert status()["character_id"] == "yuno"
    assert purchase("signature:asta:emote").status_code == 409
    wallet_before = client.get(base + "/store/wallet", headers=auth).json()["coins"]
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda _: purchase("purse").status_code, range(2)))
    assert replies == [200, 200]
    assert (
        client.get(base + "/store/wallet", headers=auth).json()["coins"]
        == wallet_before + 10
    )
    assert status()["medals"] == 0

    async def games(n, hero):
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            season = await db.get(Season, event)
            for _ in range(n):
                await record_game(db, season, player, uuid4(), hero, now)

    asyncio.run(games(5, "yuno"))
    assert status()["points"] == 6 and status()["medals"] == 9
    assert purchase("signature:yuno:emote").status_code == 200
    assert purchase("charm:yuno").status_code == 200
    assert purchase("charm:yuno").status_code == 200
    assert status()["medals"] == 2
    asyncio.run(games(1, "yuno"))
    assert status()["medals"] == 4
    asyncio.run(games(1, "asta"))
    assert status()["medals"] == 5
    inventory = client.get(base + "/store/inventory", headers=auth).json()
    assert "signature:yuno:emote" in inventory

    async def expire():
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            after_grace = now + timedelta(days=5)
            assert await exchange_expired(db, after_grace) >= 1
            assert await exchange_expired(db, after_grace) == 0

    asyncio.run(expire())
    assert (
        client.get(base + "/store/wallet", headers=auth).json()["coins"]
        == wallet_before + 15
    )
