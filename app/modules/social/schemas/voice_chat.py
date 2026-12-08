from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SignalKind = Literal["offer", "answer", "candidate"]


class VoicePeer(BaseModel):
    player_id: UUID
    name: str
    # Changes every time the player joins, so a rejoin starts a new connection.
    session: str


class IceServer(BaseModel):
    urls: list[str]
    username: str | None = None
    credential: str | None = None


class VoiceChannel(BaseModel):
    """Who is talking in a channel, without joining it."""

    peers: list[VoicePeer]


class VoiceJoined(BaseModel):
    session: str
    peers: list[VoicePeer]
    ice_servers: list[IceServer]
    # True: connect through the relay only, so players never see each
    # other's network address.
    relay_only: bool


class VoicePoll(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: str = Field(min_length=1, max_length=64)
    after: str | None = Field(default=None, pattern=r"^\d+-\d+$")


class VoiceSignalPost(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: str = Field(min_length=1, max_length=64)
    to_id: UUID
    to_session: str = Field(min_length=1, max_length=64)
    # Names one peer connection, so late messages for an old one are ignored.
    link: str = Field(min_length=1, max_length=64)
    kind: SignalKind
    # A WebRTC session description or ICE candidate, as JSON text.
    data: str = Field(min_length=1, max_length=16_000)


class VoiceLinkReport(BaseModel):
    """How one browser-to-browser audio link went, for the server log only."""

    model_config = ConfigDict(extra="forbid")

    session: str = Field(min_length=1, max_length=64)
    to_id: UUID
    state: Literal["connected", "failed", "disconnected", "no_audio"]
    # Short browser facts, e.g. "ice=failed local=relay remote=relay".
    detail: str = Field(default="", max_length=200, pattern=r"^[\w =:/.,-]*$")


class VoiceSignal(BaseModel):
    id: str
    from_id: UUID
    from_session: str
    link: str
    kind: SignalKind
    data: str


class VoiceUpdate(BaseModel):
    peers: list[VoicePeer]
    signals: list[VoiceSignal]
    next_after: str | None
