from datetime import date, datetime

from pydantic import BaseModel, Field


class DailyMatchCoins(BaseModel):
    earned: int = Field(ge=0)
    limit: int = Field(ge=1)
    resets_at: datetime


class WalletView(BaseModel):
    coins: int
    daily_match_coins: DailyMatchCoins | None = None


class DailyLoginReward(BaseModel):
    reward_coins: int
    credited: bool
    balance: int
    server_time: datetime
    resets_at: datetime


class CatalogItem(BaseModel):
    sku: str
    label: str
    slot: str
    price: int
    owned: bool
    equipped: bool
    festival: str | None = None
    available: bool = True
    available_until: date | None = None
