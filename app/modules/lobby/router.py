from uuid import UUID

from fastapi import APIRouter

from app.core.dependencies import PlatformDep
from app.modules.identity.dependencies import CurrentPlayer, PlayerWrites
from app.modules.lobby.dependencies import Lobby
from app.modules.lobby.schemas.queue import QueueRequest, QueueStatus
from app.modules.lobby.schemas.rooms import ReadyRequest, Room, RoomCreate
from app.modules.lobby.services.rematch import finished_table
from app.modules.progression.helpers.clock import utc_now
from app.modules.progression.services import finals, seasons
from app.modules.progression.services.play_setup import require_online_setup

rooms = APIRouter(prefix="/api/v1/rooms", tags=["Rooms"])
rematches = APIRouter(prefix="/api/v1/games", tags=["Rooms"])
matchmaking = APIRouter(prefix="/api/v1/matchmaking", tags=["Matchmaking"])


@rooms.post("", status_code=201, dependencies=PlayerWrites)
async def create_room(
    body: RoomCreate, player: CurrentPlayer, lobby: Lobby, platform: PlatformDep
) -> Room:
    async with platform.sessions.begin() as db:
        characters = await require_online_setup(db, [player.profile.id])
        if body.finals:
            now = utc_now()
            season = await seasons.active_season(db, now)
            await finals.require_finalist(db, season, player.profile.id, now)
    return await lobby.create_room(
        player.profile,
        body.capacity,
        finals=body.finals,
        character=characters[player.profile.id],
    )


@rooms.get("/{room_id}")
async def get_room(room_id: UUID, player: CurrentPlayer, lobby: Lobby) -> Room:
    return await lobby.room("get_room", player.profile, room_id)


@rooms.post("/{room_id}/join", dependencies=PlayerWrites)
async def join_room(
    room_id: UUID, player: CurrentPlayer, lobby: Lobby, platform: PlatformDep
) -> Room:
    async with platform.sessions.begin() as db:
        characters = await require_online_setup(db, [player.profile.id])
        now = utc_now()
        season = await seasons.active_season(db, now)
        finalist = await finals.is_finalist(db, season, player.profile.id, now)
    return await lobby.room(
        "join_room",
        player.profile,
        room_id,
        finalist=finalist,
        character=characters[player.profile.id],
    )


@rooms.put("/{room_id}/ready", dependencies=PlayerWrites)
async def ready(
    room_id: UUID,
    body: ReadyRequest,
    player: CurrentPlayer,
    lobby: Lobby,
    platform: PlatformDep,
) -> Room:
    if body.ready:
        async with platform.sessions.begin() as db:
            await require_online_setup(db, [player.profile.id])
    return await lobby.room("ready", player.profile, room_id, ready=body.ready)


@rooms.delete("/{room_id}/members/{player_id}", dependencies=PlayerWrites)
async def kick(
    room_id: UUID, player_id: UUID, player: CurrentPlayer, lobby: Lobby
) -> Room:
    return await lobby.room("kick", player.profile, room_id, target=str(player_id))


@rooms.post("/{room_id}/leave", status_code=204, dependencies=PlayerWrites)
async def leave_room(room_id: UUID, player: CurrentPlayer, lobby: Lobby) -> None:
    await lobby.leave_room(player.profile, room_id)


@matchmaking.post("/join", dependencies=PlayerWrites)
async def queue(
    body: QueueRequest, player: CurrentPlayer, lobby: Lobby, platform: PlatformDep
) -> QueueStatus:
    async with platform.sessions.begin() as db:
        characters = await require_online_setup(db, [player.profile.id])
    return await lobby.join_queue(
        player.profile, body.mode, characters[player.profile.id]
    )


@matchmaking.get("/status")
async def queue_status(player: CurrentPlayer, lobby: Lobby) -> QueueStatus:
    return await lobby.queue_status(player.profile)


@matchmaking.post("/cancel", dependencies=PlayerWrites)
async def cancel_queue(player: CurrentPlayer, lobby: Lobby) -> QueueStatus:
    return await lobby.cancel_queue(player.profile)


@rematches.post("/{game_id}/rematch", dependencies=PlayerWrites)
async def rematch(
    game_id: UUID, player: CurrentPlayer, lobby: Lobby, platform: PlatformDep
) -> Room:
    """Ask for a rematch with the humans of a finished match. The first call
    opens the rematch room; the others join it. Poll GET /rooms/{id} to see who
    has taken a seat."""
    table = await finished_table(platform, game_id, player.profile.id)
    finalist = False
    async with platform.sessions.begin() as db:
        characters = await require_online_setup(db, [player.profile.id])
        if table.finals:
            now = utc_now()
            season = await seasons.active_season(db, now)
            await finals.require_finalist(db, season, player.profile.id, now)
            finalist = True
    return await lobby.rematch(
        player.profile,
        game_id,
        capacity=table.capacity,
        mode=table.mode,
        finals=table.finals,
        finalist=finalist,
        character=characters[player.profile.id],
    )
