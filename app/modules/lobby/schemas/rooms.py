from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.lobby.schemas.queue import Mode


class Seat(BaseModel):
    player_id: UUID | None = None
    display_name: str
    ready: bool
    bot: bool
    # The player's online character; None for bots and for older stored rooms.
    character_id: str | None = None


class Room(BaseModel):
    id: UUID
    host_id: UUID
    capacity: int
    status: Literal["waiting", "ready", "playing", "finished"]
    revision: int = 0
    start_at_ms: int | None = None
    ready_locks_at_ms: int | None = None
    accept_until_ms: int | None = None
    server_now_ms: int | None = None
    game_id: UUID | None = None
    mode: Mode | None = None
    # A season finals table: qualified players only, no bots.
    finals: bool = False
    seats: list[Seat]


class RoomCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capacity: int = Field(default=4, ge=2, le=5, strict=True)
    finals: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def finals_table_size(self) -> RoomCreate:
        if self.finals and self.capacity > 4:
            raise ValueError("A finals table seats 2 to 4")
        return self


class ReadyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ready: bool = Field(strict=True)
