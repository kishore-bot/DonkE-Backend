import json
from uuid import UUID, uuid4

from app.core.errors import AppError
from app.modules.identity.schemas.profile import Profile
from app.modules.lobby.dto.claim import Claim
from app.modules.lobby.helpers.selection import TableFacts, choose
from app.modules.lobby.repositories.lobby import LobbyConflict, LobbyRepository
from app.modules.lobby.schemas.queue import Mode, QueueStatus
from app.modules.lobby.schemas.rooms import Room

MATCH_SEATS = 4


QUEUES: tuple[tuple[Mode, str], ...] = (
    ("classic", "classic"),
    ("ranked", "ranked:wood_bronze"),
    ("ranked", "ranked:silver_gold"),
    ("ranked", "ranked:diamond_master"),
    ("ranked", "ranked:champion_legend"),
)


ERRORS = {
    "game_in_progress": (409, "Leave an active match through the game connection"),
    "room_not_found": (404, "Room not found"),
    "seat_not_found": (404, "Seat not found"),
    "player_busy": (409, "Leave your current room or queue first"),
    "room_full": (409, "This room is full"),
    "room_locked": (409, "The ready countdown is locked. The match is about to start."),
    "finalists_only": (403, "Only qualified players can join the finals"),
    "matchmade_room": (409, "The lobby is managed by matchmaking"),
    "host_required": (403, "Only the host can remove a seat"),
    "cannot_kick_self": (422, "Use leave to give up your own seat"),
    "rematch_started": (409, "That rematch has already started"),
    "id_collision": (503, "Could not allocate a lobby resource. Try again"),
}


def queue_for(mode: Mode, mmr: int) -> str:
    if mode == "classic":
        return "classic"
    if mmr < 1600:
        return "ranked:wood_bronze"
    if mmr < 2800:
        return "ranked:silver_gold"
    if mmr < 4000:
        return "ranked:diamond_master"
    return "ranked:champion_legend"


class LobbyService:
    def __init__(self, repository: LobbyRepository, facts: TableFacts | None = None):
        self.repository = repository
        # The matchmaking worker passes facts to enable skill-aware tables;
        # without them, claims take the queue head in order.
        self.facts = facts

    async def _command(self, operation: str, **fields: str | int | bool | None) -> dict:
        # Lua reads a JSON null as a truthy value, so absent fields are left out.
        present = {key: value for key, value in fields.items() if value is not None}
        try:
            return await self.repository.execute(operation, **present)
        except LobbyConflict as exc:
            error = ERRORS.get(exc.code)
            if error is None:
                raise
            raise AppError(error[0], exc.code, error[1]) from exc

    async def room(
        self,
        operation: str,
        player: Profile,
        room_id: UUID,
        **fields: str | int | bool | None,
    ) -> Room:
        return Room.model_validate(
            await self._command(
                operation,
                room_id=str(room_id),
                player=str(player.id),
                name=player.display_name,
                **fields,
            )
        )

    async def create_room(
        self,
        player: Profile,
        capacity: int,
        *,
        finals: bool = False,
        character: str | None = None,
    ) -> Room:
        return await self.room(
            "create_room",
            player,
            uuid4(),
            capacity=capacity,
            finals=finals,
            character=character,
        )

    async def rematch(
        self,
        player: Profile,
        game_id: UUID,
        *,
        capacity: int,
        mode: Mode | None,
        finals: bool,
        finalist: bool,
        character: str | None,
    ) -> Room:
        """Create or join the one rematch room of a finished game."""
        return await self.room(
            "rematch",
            player,
            uuid4(),
            game_id=str(game_id),
            capacity=capacity,
            mode=mode,
            finals=finals,
            finalist=finalist,
            character=character,
        )

    async def set_character(self, player: UUID, character: str | None) -> None:
        """Refresh the portrait on a waiting seat or queue entry."""
        await self._command("character", player=str(player), character=character)

    async def leave_room(self, player: Profile, room_id: UUID) -> None:
        await self._command("leave_room", player=str(player.id), room_id=str(room_id))

    async def join_queue(
        self, player: Profile, mode: Mode, character: str | None = None
    ) -> QueueStatus:
        result = await self._command(
            "enqueue",
            player=str(player.id),
            name=player.display_name,
            mode=mode,
            queue=queue_for(mode, player.mmr),
            character=character,
        )
        return QueueStatus.model_validate(result)

    async def join_party(
        self,
        party_id: UUID,
        roster: list[Profile],
        characters: dict[UUID, str | None] | None = None,
    ) -> QueueStatus:
        result = await self._command(
            "enqueue_party",
            player=str(roster[0].id),
            party=str(party_id),
            roster=json.dumps(
                [
                    {
                        "player_id": str(member.id),
                        "name": member.display_name,
                        "character": (characters or {}).get(member.id),
                    }
                    for member in roster
                ]
            ),
        )
        return QueueStatus.model_validate(result)

    async def queue_status(self, player: Profile) -> QueueStatus:
        return QueueStatus.model_validate(
            await self._command("status", player=str(player.id))
        )

    async def cancel_queue(self, player: Profile) -> QueueStatus:
        return QueueStatus.model_validate(
            await self._command("cancel", player=str(player.id))
        )

    async def claim(self, mode: Mode, queue: str) -> Claim | None:
        claim = Claim(uuid4(), uuid4())
        fields: dict[str, str | int | bool] = {}
        if self.facts is not None:
            head = await self.repository.execute("peek", queue=queue)
            entries = head.get("entries") or []  # cjson encodes [] as {}
            if not entries:
                return None
            skills, avoid = await self.facts.load(
                [UUID(entry["player_id"]) for entry in entries]
            )
            chosen = choose(
                entries,
                head["now"],
                skills,
                avoid,
                MATCH_SEATS,
                self.repository.parameters["bot_wait_ms"] / 1000,
            )
            if chosen is None:
                return None
            fields["only"] = ",".join(chosen)
        result = await self.repository.execute(
            "claim",
            mode=mode,
            queue=queue,
            owner=str(claim.owner),
            claim_id=str(claim.id),
            seats=MATCH_SEATS,
            **fields,
        )
        return claim if "claim_id" in result else None

    async def finalize(self, claim: Claim) -> Room | None:
        try:
            result = await self.repository.execute(
                "finalize",
                claim_id=str(claim.id),
                owner=str(claim.owner),
                room_id=str(uuid4()),
            )
        except LobbyConflict as exc:
            if exc.code in {"claim_lost", "claim_cancelled"}:
                return None
            raise
        return Room.model_validate(result)

    async def rollback(self, claim: Claim) -> None:
        try:
            await self.repository.execute(
                "rollback", claim_id=str(claim.id), owner=str(claim.owner)
            )
        except LobbyConflict as exc:
            if exc.code != "claim_lost":
                raise

    async def recover(self) -> int:
        return int((await self.repository.execute("recover"))["count"])
