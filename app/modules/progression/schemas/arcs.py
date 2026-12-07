from typing import Literal

from pydantic import BaseModel

type Hero = Literal["asta", "yuno"]


class ArcChoice(BaseModel):
    hero: Hero
    chapter: str


class ArcView(BaseModel):
    starter: Hero | None
    active: Hero | None
    cleared: dict[str, int]
