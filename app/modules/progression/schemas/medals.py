from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class MedalOffer(BaseModel):
    sku: str
    title: str
    price: int
    owned: bool


class MedalShop(BaseModel):
    season_id: UUID
    title: str
    ends_at: datetime
    redeem_until: datetime
    points: int
    medals: int
    bonus_in: int
    character_id: str | None
    offers: list[MedalOffer]
