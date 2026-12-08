"""Voice chat signalling in Redis. Audio travels between browsers; the server
only keeps who is in a channel and passes their connection messages along."""

import contextlib
import time
from collections.abc import Awaitable
from typing import Any, cast
from uuid import UUID

from redis.exceptions import RedisError

from app.core.platform import Platform
from app.modules.social.helpers.redis_keys import key, text
from app.modules.social.repositories.chat import stream_rows
from app.modules.social.schemas.voice_chat import (
    VoicePeer,
    VoiceSignal,
    VoiceSignalPost,
)

# A player who stops polling for this long has left.
PEER_SECONDS = 12
SIGNAL_SECONDS = 60
SIGNAL_KEEP = 200
# One blocking read stays under the Redis client's 2 s socket timeout
# (app/core/platform.py); a longer block times out and drops the connection.
WAIT_STEP_MS = 1500


def _peers_key(platform: Platform, channel: str) -> str:
    return key(platform, "voice-chat", channel, "peers")


def _signals_key(platform: Platform, channel: str, player: UUID) -> str:
    return key(platform, "voice-chat", channel, "signals", player)


async def peers(platform: Platform, channel: str) -> dict[UUID, VoicePeer]:
    rows = await cast(
        "Awaitable[dict[str, str]]",
        platform.redis.hgetall(_peers_key(platform, channel)),
    )
    found = (VoicePeer.model_validate_json(text(value)) for value in rows.values())
    return {peer.player_id: peer for peer in found}


async def peer(platform: Platform, channel: str, player: UUID) -> VoicePeer | None:
    value = await cast(
        "Awaitable[str | None]",
        platform.redis.hget(_peers_key(platform, channel), str(player)),
    )
    return None if value is None else VoicePeer.model_validate_json(text(value))


async def enter(platform: Platform, channel: str, joined: VoicePeer) -> None:
    """Adds the player, replacing an earlier session of theirs."""
    name = _peers_key(platform, channel)
    field = str(joined.player_id)
    async with platform.redis.pipeline(transaction=True) as pipe:
        pipe.hset(name, field, joined.model_dump_json())
        pipe.hexpire(name, PEER_SECONDS, field)
        await pipe.execute()
    await _wake_others(platform, channel, joined.player_id)


async def keep(platform: Platform, channel: str, player: UUID) -> None:
    name = _peers_key(platform, channel)
    await platform.redis.execute_command(
        "HEXPIRE", name, PEER_SECONDS, "FIELDS", 1, str(player)
    )


async def remove(platform: Platform, channel: str, player: UUID) -> None:
    await platform.redis.execute_command(
        "HDEL", _peers_key(platform, channel), str(player)
    )
    await _wake_others(platform, channel, player)


async def _wake_others(platform: Platform, channel: str, mover: UUID) -> None:
    """Nudge the other members' streams so a waiting poll notices the roster
    change at once. The marker carries no recipient, so `read_signals` skips it."""
    roster = await peers(platform, channel)
    for member in roster:
        if member == mover:
            continue
        stream = _signals_key(platform, channel, member)
        await platform.redis.xadd(
            stream,
            {"to_session": "", "kind": "roster"},
            maxlen=SIGNAL_KEEP,
            approximate=True,
        )
        await platform.redis.expire(stream, SIGNAL_SECONDS)


async def wait_signal(
    platform: Platform, channel: str, player: UUID, after: str | None, block_ms: int
) -> None:
    """Block until a new entry lands on the player's stream, or the timeout
    passes. Capped below the peer timeout so the caller can refresh presence
    before it expires."""
    ceiling = max(0, (PEER_SECONDS - 3) * 1000)
    block = min(block_ms, ceiling)
    if block <= 0:
        return
    stream = _signals_key(platform, channel, player)
    # The caller re-reads the stream regardless, so a transient wait error is fine.
    with contextlib.suppress(RedisError):
        cursor = after
        if cursor is None:
            # Pin "now" once, so nothing written between two short waits is missed.
            last = await platform.redis.xrevrange(stream, count=1)
            cursor = text(last[0][0] or "0-0") if last else "0-0"
        deadline = time.monotonic() + block / 1000
        while (left := deadline - time.monotonic()) > 0.05:
            step = max(50, min(WAIT_STEP_MS, int(left * 1000)))
            if await platform.redis.xread({stream: cursor}, count=1, block=step):
                return


async def send_signal(
    platform: Platform, channel: str, sender: UUID, signal: VoiceSignalPost
) -> None:
    stream = _signals_key(platform, channel, signal.to_id)
    fields: dict[Any, Any] = {
        "from_id": str(sender),
        "from_session": signal.session,
        "to_session": signal.to_session,
        "link": signal.link,
        "kind": signal.kind,
        "data": signal.data,
    }
    await platform.redis.xadd(stream, fields, maxlen=SIGNAL_KEEP, approximate=True)
    await platform.redis.expire(stream, SIGNAL_SECONDS)


async def read_signals(
    platform: Platform,
    channel: str,
    player: UUID,
    session: str,
    after: str | None,
    hidden: set[UUID],
) -> tuple[list[VoiceSignal], str | None]:
    """Messages for this session after `after`, and where to read from next."""
    stream = _signals_key(platform, channel, player)
    # "0-0" reads from the oldest entry; the first poll must not skip any.
    rows = await stream_rows(platform, stream, after or "0-0", 100)
    signals: list[VoiceSignal] = []
    for entry, fields in rows:
        after = entry
        if fields["to_session"] != session:
            continue
        signal = VoiceSignal.model_validate({"id": entry, **fields})
        if signal.from_id not in hidden:
            signals.append(signal)
    return signals, after
