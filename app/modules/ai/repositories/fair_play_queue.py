from pathlib import Path
from typing import cast

from app.core.platform import Platform
from app.modules.matches.helpers.keys import pending_analysis_key

QUEUE_SCORE = 50
BATCH = 3
LEASE_SECONDS = 300
MAX_ATTEMPTS = 4
CLAIM = Path(__file__).with_name("claim_analysis.lua").read_text(encoding="utf-8")


async def claim_pending(
    platform: Platform, owner: str, limit: int = BATCH
) -> list[str]:
    if limit <= 0:
        return []
    pending = cast(
        "list[str | bytes]",
        await platform.redis.execute_command(
            "EVAL",
            CLAIM,
            1,
            pending_analysis_key(platform),
            "claim",
            owner,
            limit,
            LEASE_SECONDS * 1_000,
            MAX_ATTEMPTS,
        ),
    )
    return [item.decode() if isinstance(item, bytes) else item for item in pending]


async def transition(
    platform: Platform, action: str, owner: str, game: str, reason: str = ""
) -> bool:
    return bool(
        await platform.redis.execute_command(
            "EVAL",
            CLAIM,
            1,
            pending_analysis_key(platform),
            action,
            owner,
            game,
            reason,
            MAX_ATTEMPTS,
            LEASE_SECONDS * 1000,
        )
    )
