import logging
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Path, Query

from app.core.errors import AppError
from app.core.rate_limit import limit
from app.modules.identity.dependencies import CurrentPlayer
from app.modules.identity.dto.principal import Principal
from app.modules.matches.services.match import MatchService
from app.modules.social.controllers.chat import UUID_TEXT, chat_stream
from app.modules.social.dependencies import RoomInvites
from app.modules.social.helpers.ice import ice_servers, relay_configured
from app.modules.social.helpers.moderation import pair
from app.modules.social.repositories import voice_chat as voice_repo
from app.modules.social.repositories.safety import (
    blocked_with,
    ensure_can_chat,
    ensure_not_blocked,
)
from app.modules.social.schemas import voice_chat
from app.modules.social.schemas.voice_chat import (
    VoiceLinkReport,
    VoicePeer,
    VoicePoll,
    VoiceSignalPost,
)
from app.modules.social.services.room_invites import RoomInviteService

router = APIRouter()
# Voice audio never reaches the server, so these lines are the only record of
# why a call did or did not connect. No addresses or credentials are logged.
logger = logging.getLogger("donke.voice")

Channel = Annotated[str, Path(pattern=rf"^(match|friend):{UUID_TEXT}$")]


def stored_name(channel: str, player: UUID) -> str:
    """Where a channel is kept. Both friends reach the same conversation."""
    kind, _, target = channel.partition(":")
    if kind == "match":
        return f"match:{UUID(target)}"
    first, second = pair(player, UUID(target))
    return f"friends:{first}:{second}"


async def voice_stream(
    social: RoomInviteService, principal: Principal, channel: str
) -> str:
    """Check the player may talk in the channel and return where it is stored."""
    kind, _, target = channel.partition(":")
    if kind == "friend":
        return await chat_stream(social, principal, channel)
    # Seated players who have not left the match.
    await MatchService(social.platform).load_for_socket(
        UUID(target), principal.profile.id
    )
    return stored_name(channel, principal.profile.id)


async def allowed_stream(
    social: RoomInviteService, principal: Principal, channel: str
) -> str:
    """`voice_stream`, unless a moderator has muted the player."""
    stream = await voice_stream(social, principal, channel)
    async with social.platform.sessions() as db:
        await ensure_can_chat(db, principal.profile.id)
    return stream


async def audible_peers(
    social: RoomInviteService, stream: str, player: UUID
) -> tuple[list[VoicePeer], set[UUID]]:
    """The other people in the channel, without anyone blocked either way."""
    async with social.platform.sessions() as db:
        hidden = await blocked_with(db, player)
    found = await voice_repo.peers(social.platform, stream)
    unheard = {player, *hidden}
    others = [peer for peer_id, peer in found.items() if peer_id not in unheard]
    return sorted(others, key=lambda peer: (peer.name, peer.session)), hidden


async def own_session(
    social: RoomInviteService, stream: str, player: UUID, session: str
) -> None:
    current = await voice_repo.peer(social.platform, stream, player)
    if current is None:
        raise AppError(409, "voice_expired", "Voice chat disconnected. Join again")
    if current.session != session:
        raise AppError(409, "voice_replaced", "Voice chat moved to another window")


@router.get("/voice-chat/{channel}")
async def view_voice_channel(
    channel: Channel, player: CurrentPlayer, social: RoomInvites
) -> voice_chat.VoiceChannel:
    """Who is talking in a match or friend channel."""
    await limit(social.platform, "voice_view", str(player.profile.id), 120, 60)
    stream = await voice_stream(social, player, channel)
    others, _ = await audible_peers(social, stream, player.profile.id)
    return voice_chat.VoiceChannel(peers=others)


@router.post("/voice-chat/{channel}", status_code=201)
async def join_voice_channel(
    channel: Channel, player: CurrentPlayer, social: RoomInvites
) -> voice_chat.VoiceJoined:
    """Join, then poll every few seconds to stay in the channel."""
    player_id = player.profile.id
    await limit(social.platform, "voice_join", str(player_id), 20, 60)
    stream = await allowed_stream(social, player, channel)
    joined = VoicePeer(
        player_id=player_id, name=player.profile.display_name, session=uuid4().hex
    )
    await voice_repo.enter(social.platform, stream, joined)
    others, _ = await audible_peers(social, stream, player_id)
    settings = social.platform.settings
    servers = ice_servers(settings, player_id)
    # Matches seat strangers, so a configured relay hides their addresses.
    relay_only = channel.startswith("match:") and relay_configured(settings)
    logger.info(
        "voice join channel=%s player=%s session=%s others=%d relay_only=%s turn=%s",
        channel,
        player_id,
        joined.session[:8],
        len(others),
        relay_only,
        any(server.username for server in servers),
    )
    return voice_chat.VoiceJoined(
        session=joined.session,
        peers=others,
        ice_servers=servers,
        relay_only=relay_only,
    )


@router.post("/voice-chat/{channel}/poll")
async def poll_voice_channel(
    channel: Channel, body: VoicePoll, player: CurrentPlayer, social: RoomInvites
) -> voice_chat.VoiceUpdate:
    """Stay in the channel and collect connection messages from the others."""
    player_id = player.profile.id
    await limit(social.platform, "voice_poll", str(player_id), 240, 60)
    try:
        stream = await allowed_stream(social, player, channel)
    except AppError as refused:
        logger.info(
            "voice poll refused channel=%s player=%s code=%s",
            channel,
            player_id,
            refused.code,
        )
        # Muted, blocked or out of the match: others stop connecting at once.
        await voice_repo.remove(
            social.platform, stored_name(channel, player_id), player_id
        )
        raise
    await own_session(social, stream, player_id, body.session)
    await voice_repo.keep(social.platform, stream, player_id)
    others, hidden = await audible_peers(social, stream, player_id)
    signals, cursor = await voice_repo.read_signals(
        social.platform, stream, player_id, body.session, body.after, hidden
    )
    block_ms = social.platform.settings.voice_chat_poll_block_ms
    if not signals and block_ms:
        # Nothing waiting: hold the request open until a message or roster
        # change arrives, so an idle channel barely polls. Presence, peers and
        # the muted check are all refreshed once the wait ends.
        await voice_repo.wait_signal(
            social.platform, stream, player_id, cursor, block_ms
        )
        await own_session(social, stream, player_id, body.session)
        await voice_repo.keep(social.platform, stream, player_id)
        others, hidden = await audible_peers(social, stream, player_id)
        signals, cursor = await voice_repo.read_signals(
            social.platform, stream, player_id, body.session, cursor, hidden
        )
    return voice_chat.VoiceUpdate(peers=others, signals=signals, next_after=cursor)


@router.post("/voice-chat/{channel}/signals", status_code=204)
async def send_voice_signal(
    channel: Channel,
    body: VoiceSignalPost,
    player: CurrentPlayer,
    social: RoomInvites,
) -> None:
    """Pass an offer, answer or ICE candidate to one other player."""
    player_id = player.profile.id
    await limit(social.platform, "voice_signal", str(player_id), 400, 60)
    stream = await allowed_stream(social, player, channel)
    await own_session(social, stream, player_id, body.session)
    async with social.platform.sessions() as db:
        await ensure_not_blocked(db, player_id, body.to_id)
    target = await voice_repo.peer(social.platform, stream, body.to_id)
    if target is None or target.session != body.to_session or body.to_id == player_id:
        logger.info(
            "voice signal to a gone peer channel=%s player=%s kind=%s",
            channel,
            player_id,
            body.kind,
        )
        raise AppError(404, "voice_peer_gone", "That player left voice chat")
    await voice_repo.send_signal(social.platform, stream, player_id, body)
    if body.kind != "candidate":
        logger.info(
            "voice %s channel=%s from=%s to=%s",
            body.kind,
            channel,
            player_id,
            body.to_id,
        )


@router.post("/voice-chat/{channel}/report", status_code=204)
async def report_voice_link(
    channel: Channel, body: VoiceLinkReport, player: CurrentPlayer, social: RoomInvites
) -> None:
    """The browser says how a link to another player went. Logged only."""
    player_id = player.profile.id
    await limit(social.platform, "voice_report", str(player_id), 60, 60)
    logger.info(
        "voice link %s channel=%s player=%s to=%s %s",
        body.state,
        channel,
        player_id,
        body.to_id,
        body.detail,
    )


@router.delete("/voice-chat/{channel}", status_code=204)
async def leave_voice_channel(
    channel: Channel,
    session: Annotated[str, Query(min_length=1, max_length=64)],
    player: CurrentPlayer,
    social: RoomInvites,
) -> None:
    """Leave. Only the named session is removed, never a newer one."""
    player_id = player.profile.id
    stream = stored_name(channel, player_id)
    current = await voice_repo.peer(social.platform, stream, player_id)
    if current is not None and current.session == session:
        await voice_repo.remove(social.platform, stream, player_id)
        logger.info("voice leave channel=%s player=%s", channel, player_id)
