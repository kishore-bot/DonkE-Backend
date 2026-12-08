"""Logging, set up once per process from settings."""

import logging

from app.core.config import Settings


def setup(settings: Settings) -> None:
    """Applies DONKE_LOG_LEVEL to the process's root logger."""
    level = getattr(logging, settings.log_level)
    logging.basicConfig(level=level)
    logging.getLogger().setLevel(level)
