import asyncio
import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import cast

from app.core.platform import Platform
from app.modules.admin.services import flags
from app.modules.ai.dto.provider import Models, Selected, Written
from app.modules.ai.providers.base import AIProvider
from app.modules.ai.providers.registry import build_provider

logger = logging.getLogger(__name__)

RESERVE = """
if tonumber(redis.call('GET', KEYS[2]) or '0') >= 3 then return 0 end
if tonumber(redis.call('HGET', KEYS[1], ARGV[1]) or '0') >= tonumber(ARGV[2]) then return 0 end
local estimate, cap = tonumber(ARGV[4]), tonumber(ARGV[5])
if estimate > 0 then
    local used = tonumber(redis.call('HGET', KEYS[1], 'generation_budget_tokens') or '0')
    if cap > 0 and used + estimate > cap then return 0 end
    redis.call('HINCRBY', KEYS[1], 'generation_budget_tokens', estimate)
end
redis.call('HINCRBY', KEYS[1], ARGV[1], 1)
redis.call('HINCRBY', KEYS[1], ARGV[3], 1)
redis.call('EXPIRE', KEYS[1], 172800)
return 1
"""
FAILURE = """
redis.call('INCR', KEYS[1])
redis.call('EXPIRE', KEYS[1], 60)
"""


class Gateway:
    def __init__(self, platform: Platform, provider: AIProvider | None):
        self.platform = platform
        self.provider = provider
        self.limit = asyncio.Semaphore(4)

    @property
    def models(self) -> Models:
        """Model ids that key caches and embeddings. Without a provider (or a
        fake that declares none) they fall back to the configured ids."""
        models = getattr(self.provider, "models", None)
        if isinstance(models, Models):
            return models
        settings = self.platform.settings
        return Models(
            text=settings.gemini_text_model,
            voice=settings.gemini_voice_model,
            embedding=settings.gemini_embedding_model,
        )

    def key(self, name: str) -> str:
        return f"{self.platform.settings.redis_prefix}:ai:{name}"

    def usage_key(self) -> str:
        return self.key(f"usage:{datetime.now(UTC).date()}")

    async def count(self, usage: str, field: str, amount: int = 1) -> None:
        async with self.platform.redis.pipeline(transaction=True) as pipe:
            pipe.hincrby(usage, field, amount)
            pipe.expire(usage, 172800)
            await pipe.execute()

    async def usage(self) -> dict[str, int]:
        raw = await self.platform.redis.hgetall(self.usage_key())
        return {name: int(total) for name, total in cast("dict[str, str]", raw).items()}

    async def call[T](
        self,
        feature: str,
        operation: Callable[[AIProvider], Awaitable[T]],
        *,
        voice: bool = False,
        generation_estimate: int = 0,
    ) -> T | None:
        provider = self.provider
        if provider is None:
            return None
        live = await flags.current(self.platform)
        if not live["ai_enabled"]:
            return None
        budget = live["ai_voice_daily_calls" if voice else "ai_text_daily_calls"]
        bucket = "voice" if voice else "text"
        usage = self.usage_key()
        breaker = self.key(f"breaker:{bucket}")
        redis = self.platform.redis
        allowed = await redis.execute_command(
            "EVAL",
            RESERVE,
            2,
            usage,
            breaker,
            f"{bucket}_calls",
            budget,
            f"{feature}_calls",
            generation_estimate,
            self.platform.settings.ai_text_daily_tokens or 0,
        )
        if not allowed:
            return None
        try:
            async with asyncio.timeout(12 if voice else 6), self.limit:
                result = await operation(provider)
        except Exception as error:
            logger.info("AI %s request failed (%s)", feature, type(error).__name__)
            await self.count(usage, f"{feature}_failures")
            await redis.execute_command("EVAL", FAILURE, 1, breaker)
            return None
        await redis.delete(breaker)
        if isinstance(result, Selected | Written):
            actual = max(0, result.tokens)
            async with redis.pipeline(transaction=True) as pipe:
                pipe.hincrby(usage, f"{feature}_tokens", actual)
                if actual and generation_estimate:
                    pipe.hincrby(
                        usage, "generation_budget_tokens", actual - generation_estimate
                    )
                pipe.expire(usage, 172800)
                await pipe.execute()
        elif voice and isinstance(result, bytes):
            await self.count(usage, "voice_audio_bytes", len(result))
        return result

    async def write(self, task: str, prompt: str) -> Written | None:
        # Reserve prompt bytes plus output and provider instruction overhead.
        return await self.call(
            task,
            lambda provider: provider.write(task, prompt),
            generation_estimate=len(prompt.encode()) + 200 + 256,
        )

    async def select(self, task: str, prompt: str, allowed: set[str]) -> str | None:
        result = await self.call(
            task,
            lambda provider: provider.select(task, prompt),
            generation_estimate=len(prompt.encode()) + 120 + 256,
        )
        if result is None:
            return None
        if result.key in allowed:
            return result.key
        await self.count(self.usage_key(), f"{task}_invalid")
        return None

    async def embeddings(
        self, texts: list[str], *, query: bool
    ) -> list[list[float]] | None:
        feature = "embedding_query" if query else "embedding_index"
        response = await self.call(
            feature,
            lambda provider: provider.embed(texts, query=query),
        )
        if (
            response is None
            or len(response) != len(texts)
            or any(
                len(values) != 768 or not all(math.isfinite(value) for value in values)
                for values in response
            )
        ):
            return None
        await self.count(self.usage_key(), f"{feature}_successes")
        await self.count(self.usage_key(), "embedding_vectors", len(response))
        return response


@asynccontextmanager
async def open_gateway(
    platform: Platform, provider: AIProvider | None = None
) -> AsyncIterator[Gateway]:
    """`provider` overrides the configured backend; one built here is closed here."""
    client = build_provider(platform.settings) if provider is None else None
    try:
        yield Gateway(platform, provider or client)
    finally:
        if client is not None:
            await client.close()
