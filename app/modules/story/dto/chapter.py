from dataclasses import dataclass

from app.modules.game.schemas.story import StoryRoute


@dataclass(frozen=True, slots=True)
class Chapter:
    id: str
    act: int
    title: str
    rival: str
    seed: int
    coins: int
    points: int
    requires: str | None = None
    # A chapter with a route plays only that route, on every attempt and retry.
    route: StoryRoute | None = None
