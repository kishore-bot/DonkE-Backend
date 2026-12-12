from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from test_online import client as client  # noqa: PLC0414
from test_online import headers, profile, sign_in
from test_online import settings as settings  # noqa: PLC0414
from test_season_finals import analytics, run

from app.modules.progression.helpers.clock import DAILY_MATCH_COIN_LIMIT
from app.modules.progression.services import store
from app.modules.progression.services.match_rewards import on_match

pytestmark = pytest.mark.integration


def test_daily_login_is_per_account_and_utc_day(client, monkeypatch):
    url = "/api/v1/store/daily-login"
    assert client.post(url).status_code == 401
    first = headers(sign_in(client, complete=False))
    second = headers(sign_in(client, complete=False))
    now = datetime(2026, 12, 7, 23, 59, 59, tzinfo=UTC)
    monkeypatch.setattr(store, "utc_now", lambda: now)

    def claim(auth):
        response = client.post(url, headers=auth)
        assert response.status_code == 200, response.text
        return response.json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(pool.map(claim, [first] * 4))
    assert sum(row["credited"] for row in receipts) == 1
    assert {row["balance"] for row in receipts} == {10}
    assert {row["reward_coins"] for row in receipts} == {10}
    assert {row["resets_at"] for row in receipts} == {"2026-12-08T00:00:00Z"}
    assert claim(second)["credited"]
    now += timedelta(seconds=1)
    assert claim(first)["credited"]
    assert claim(first)["balance"] == 20
    assert client.get("/api/v1/store/wallet", headers=first).json()["coins"] == 20
    assert client.get("/api/v1/store/wallet", headers=second).json()["coins"] == 10


def test_wallet_reports_daily_match_coins_until_the_cap(settings, client):
    tokens = sign_in(client, complete=False)
    auth = headers(tokens)
    player = UUID(profile(client, tokens)["id"])
    url = "/api/v1/store/wallet"

    fresh = client.get(url, headers=auth).json()["daily_match_coins"]
    resets_at = datetime.fromisoformat(fresh["resets_at"])
    assert fresh["earned"] == 0
    assert fresh["limit"] == DAILY_MATCH_COIN_LIMIT == 100
    assert resets_at.tzinfo is not None
    assert resets_at > datetime.now(UTC)

    async def settle(platform, matches):
        # A player who finishes first and escapes earns 15 coins per match.
        for _ in range(matches):
            async with platform.sessions.begin() as db:
                await on_match(
                    db,
                    analytics((player, 1, False), (None, None, False)),
                    None,
                    datetime.now(UTC),
                )

    run(settings, lambda platform: settle(platform, 1))
    after_one = client.get(url, headers=auth).json()
    assert after_one["daily_match_coins"]["earned"] == 15

    # The cap is reached partway through these seven; the rest pay nothing.
    run(settings, lambda platform: settle(platform, 7))
    capped = client.get(url, headers=auth).json()
    assert capped["daily_match_coins"]["earned"] == DAILY_MATCH_COIN_LIMIT
