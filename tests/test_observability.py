import asyncio
import logging
from types import SimpleNamespace

import pytest
from google.genai import types
from pydantic import ValidationError

from app.core import observability
from app.core.config import Settings
from app.modules.ai.providers.gemini import Gemini


def test_levels_accept_any_case():
    settings = Settings(
        _env_file=None, gemini_thinking_level="LOW", log_level="warning"
    )
    assert settings.gemini_thinking_level == "low"
    assert settings.log_level == "WARNING"


@pytest.mark.parametrize(
    ("field", "value"),
    [("gemini_thinking_level", "extreme"), ("log_level", "chatty")],
)
def test_invalid_values_are_rejected(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_log_level_applies_to_the_root_logger():
    root = logging.getLogger()
    before = root.level
    try:
        observability.setup(Settings(_env_file=None, log_level="WARNING"))
        assert root.level == logging.WARNING
    finally:
        root.setLevel(before)


def gemini_configs(level: str) -> list:
    provider = Gemini(
        Settings(_env_file=None, gemini_api_key="key", gemini_thinking_level=level)
    )
    sent = []

    async def generate_content(*, model, contents, config):
        sent.append(config)
        return SimpleNamespace(text="Nice play", usage_metadata=None)

    provider.client.aio.models.generate_content = generate_content
    try:
        asyncio.run(provider.write("commentary", "prompt"))
    finally:
        provider.client.close()
    return sent


def test_thinking_level_reaches_gemini_text_calls():
    (config,) = gemini_configs("low")
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW


def test_unset_thinking_level_keeps_the_model_default():
    (config,) = gemini_configs("")
    assert config.thinking_config is None
