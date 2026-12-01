"""The STUN and TURN servers a browser uses to reach another player."""

import base64
import hashlib
import hmac
import time
from uuid import UUID

from app.core.config import Settings
from app.modules.social.schemas.voice_chat import IceServer


def ice_servers(settings: Settings, player: UUID) -> list[IceServer]:
    """TURN passwords are signed for one player and expire, following the
    shared-secret scheme of coturn's `use-auth-secret`."""
    servers: list[IceServer] = []
    if stun := settings.voice_chat_stun_urls.split():
        servers.append(IceServer(urls=stun))
    turn = settings.voice_chat_turn_urls.split()
    secret = settings.voice_chat_turn_secret
    if turn and secret is not None:
        expires = int(time.time()) + settings.voice_chat_turn_seconds
        username = f"{expires}:{player}"
        # SHA-1 is what the TURN scheme specifies.
        digest = hmac.new(
            secret.get_secret_value().encode(), username.encode(), hashlib.sha1
        ).digest()
        credential = base64.b64encode(digest).decode()
        servers.append(IceServer(urls=turn, username=username, credential=credential))
    return servers


def relay_configured(settings: Settings) -> bool:
    return bool(settings.voice_chat_turn_urls.split())
