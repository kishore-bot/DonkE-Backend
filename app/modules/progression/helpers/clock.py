from datetime import UTC, datetime, timedelta

# Match coins a player can earn per UTC day. Enforced at award time and
# reported by the wallet, so both must read this one value.
DAILY_MATCH_COIN_LIMIT = 100


def utc_now() -> datetime:
    return datetime.now(UTC)


def utc_day_bounds(now: datetime) -> tuple[datetime, datetime]:
    """Return the UTC day start containing `now` and the next day start."""
    start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)
