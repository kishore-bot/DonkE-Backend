from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from test_online import client as client  # noqa: PLC0414
from test_online import headers, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.modules.progression.services import store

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
