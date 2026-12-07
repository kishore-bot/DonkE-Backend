from datetime import date, datetime

from pydantic import BaseModel


class WalletView(BaseModel):
    coins: int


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
