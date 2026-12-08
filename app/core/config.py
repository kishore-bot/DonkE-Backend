import re
from typing import Annotated, Literal

from pydantic import (
    Field,
    HttpUrl,
    PostgresDsn,
    RedisDsn,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?$")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DONKE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    practice_session_ttl_seconds: int = Field(default=3600, gt=0)
    practice_max_sessions: int = Field(default=128, gt=0)
    practice_sessions_per_client: int = Field(default=3, ge=1, le=50)
    practice_creates_per_minute: int = Field(default=10, ge=1, le=600)
    practice_idle_reclaim_seconds: int = Field(default=120, ge=0, le=3600)
    # Reverse proxies whose X-Forwarded-For header is trusted, as CIDRs.
    # Empty (the default): no proxy, so the direct peer address is the client.
    trusted_proxies: list[str] = Field(default=[])
    # Other web origins allowed to call the API and open match sockets, comma
    # separated, e.g. http://localhost:3000. The site's own origin needs no
    # entry. Credentials (cookies) are never shared cross-origin.
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default=[])

    @field_validator("cors_allowed_origins", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            for origin in value:
                if not isinstance(origin, str) or not ORIGIN.fullmatch(origin):
                    raise ValueError(f"Not a web origin: {origin!r}")
        return value

    postgres_dsn: PostgresDsn | None = None
    redis_dsn: RedisDsn | None = None
    auth_secret: SecretStr | None = None
    # Encrypts admin TOTP secrets at rest. Unset: derived from auth_secret.
    admin_totp_key: SecretStr | None = None
    google_client_id: str | None = None
    demo_mode: bool = False
    redis_prefix: str = Field(default="donke", pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    access_seconds: int = Field(default=1800, ge=60, le=3600)
    refresh_seconds: int = Field(default=604800, ge=3600, le=2592000)
    # A used refresh token presented again within this window is a client
    # retry (the response was lost), not theft: it gets a fresh pair.
    refresh_reuse_grace_seconds: int = Field(default=20, ge=0, le=120)
    admin_session_seconds: int = Field(default=900, ge=60, le=3600)
    room_ttl_seconds: int = Field(default=3600, ge=60, le=86400)
    queue_ttl_seconds: int = Field(default=120, ge=30, le=600)
    bot_fill_seconds: float = Field(default=10, ge=0, le=30)
    claim_lease_seconds: float = Field(default=5, gt=0, le=30)
    matchmaking_poll_seconds: float = Field(default=0.25, gt=0, le=2)

    room_start_seconds: float = Field(default=20, ge=0, le=30)
    match_accept_seconds: float = Field(default=20, gt=0, le=60)
    hand_prep_seconds: float = Field(default=20, ge=0, le=60)
    turn_seconds: float = Field(default=45, gt=0, le=120)
    bot_turn_seconds: float = Field(default=1.5, gt=0, le=5)
    match_minutes: int = Field(default=45, ge=1, le=120)
    # Turns that time out within this long of a disconnect do not count toward
    # a bot taking over the seat.
    match_away_grace_seconds: int = Field(default=180, ge=0, le=900)
    match_archive_seconds: int = Field(default=86400, ge=60, le=604800)

    # Which registered backends to use; see app/modules/ai/providers/registry.py and
    # app/core/storage.py. "none" switches the feature off.
    ai_provider: str = Field(default="gemini", max_length=40)
    storage_provider: str = Field(default="s3", max_length=40)
    # Voice chat between players, as space-separated URLs. A TURN relay
    # carries audio when a direct path is blocked and hides addresses in matches.
    voice_chat_stun_urls: str = Field(default="", max_length=500)
    voice_chat_turn_urls: str = Field(default="", max_length=500)
    voice_chat_turn_secret: SecretStr | None = None
    voice_chat_turn_seconds: int = Field(default=14400, ge=600, le=86400)
    # How long a voice poll waits for a connection message before returning
    # empty. 0 answers at once (the client paces itself); a positive value
    # long-polls, which cuts idle requests. Capped below the peer timeout so a
    # waiting poll still refreshes the player's presence in time.
    voice_chat_poll_block_ms: int = Field(default=0, ge=0, le=20000)
    gemini_api_key: SecretStr | None = None
    season_media_bucket: str | None = None
    season_media_endpoint: HttpUrl | None = None
    # Address browsers use for signed reads when it differs from the endpoint
    # the backend reaches, e.g. a local container published on localhost.
    season_media_public_endpoint: HttpUrl | None = None
    # Bucket location (S3 region or GCS location) used when the bucket is created.
    season_media_region: str | None = None
    # Google Cloud project for the "gcs" provider. Empty: the credentials' project.
    gcp_project_id: str | None = None

    @field_validator(
        "season_media_endpoint",
        "season_media_public_endpoint",
        "season_media_region",
        "gcp_project_id",
        mode="before",
    )
    @classmethod
    def empty_media_setting(cls, value: object) -> object:
        return None if value == "" else value

    # How much Gemini reasons before text answers. Empty: the model's default.
    gemini_thinking_level: Literal["", "minimal", "low", "medium", "high"] = ""
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    @field_validator("gemini_thinking_level", "log_level", mode="before")
    @classmethod
    def normal_case(cls, value: object, info: ValidationInfo) -> object:
        if not isinstance(value, str):
            return value
        return value.upper() if info.field_name == "log_level" else value.lower()

    gemini_text_model: str = "gemini-3.8-flash"
    gemini_voice_model: str = "gemini-3.8-flash-tts"
    gemini_embedding_model: str = "gemini-embedding-2"
    admin_ui_dir: str = "admin-ui"
    # Public HTTPS origin for share links, e.g. https://play.example.com.
    # Empty: links use the address the request arrived on (fine for local
    # development; set it in production behind a proxy).
    public_base_url: str = Field(
        default="", max_length=200, pattern=r"^(https://[A-Za-z0-9.-]+(:\d+)?)?$"
    )
    practice_hint_iterations: int = Field(default=200, ge=10, le=2000)
    ai_text_daily_tokens: int | None = Field(default=None, gt=0)
    ai_text_daily_calls: int = Field(default=250, ge=0, le=5000)
    ai_voice_daily_calls: int = Field(default=100, ge=0, le=5000)
    voice_concurrency: int = Field(default=2, ge=1, le=8)

    @field_validator("admin_totp_key", "voice_chat_turn_secret", mode="before")
    @classmethod
    def unset_when_blank(cls, value: object) -> object:
        # Compose passes optional keys as "" when unset; that means "not set".
        return None if isinstance(value, str) and not value.strip() else value

    @model_validator(mode="after")
    def online_settings(self) -> Settings:
        online = (self.postgres_dsn, self.redis_dsn, self.auth_secret)
        if any(value is not None for value in online) and not all(
            value is not None for value in online
        ):
            raise ValueError(
                "Online mode requires PostgreSQL, Redis, and an auth secret"
            )
        if self.postgres_dsn and self.postgres_dsn.scheme != "postgresql+asyncpg":
            raise ValueError("PostgreSQL requires the postgresql+asyncpg scheme")
        # `is not None`, not truthiness: SecretStr("") is falsy, which used to
        # let an empty signing secret skip this check.
        if (
            self.auth_secret is not None
            and len(self.auth_secret.get_secret_value().encode()) < 32
        ):
            raise ValueError("The auth secret must contain at least 32 bytes")
        if (
            self.admin_totp_key is not None
            and len(self.admin_totp_key.get_secret_value().encode()) < 32
        ):
            raise ValueError("The admin TOTP key must contain at least 32 bytes")
        relay = self.voice_chat_turn_urls.split()
        if any(not url.startswith(("turn:", "turns:")) for url in relay):
            raise ValueError("Voice relay URLs start with turn: or turns:")
        stun = self.voice_chat_stun_urls.split()
        if any(not url.startswith(("stun:", "stuns:")) for url in stun):
            raise ValueError("Voice STUN URLs start with stun: or stuns:")
        secret = self.voice_chat_turn_secret
        if relay and (secret is None or len(secret.get_secret_value()) < 32):
            raise ValueError("A voice relay needs a secret of at least 32 characters")
        if self.queue_ttl_seconds <= self.bot_fill_seconds + self.claim_lease_seconds:
            raise ValueError("The queue TTL must exceed bot fill wait plus claim lease")
        return self
