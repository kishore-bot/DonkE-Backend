from dataclasses import dataclass
from uuid import UUID

from app.core.errors import AppError
from app.core.platform import Platform
from app.modules.lobby.schemas.queue import Mode
from app.modules.matches.models.match_player import MatchPlayer
from app.modules.matches.models.match_record import MatchRecord
from app.modules.matches.repositories.matches import MatchRepository
from app.modules.matches.schemas.results import MatchReplay


@dataclass(frozen=True)
class FinishedTable:
    capacity: int
    mode: Mode | None
    finals: bool


def _missing() -> AppError:
    return AppError(404, "game_not_found", "Match not found")


async def finished_table(
    platform: Platform, game_id: UUID, player_id: UUID
) -> FinishedTable:
    """The table a finished match was played at, for a human who sat at it."""
    async with platform.sessions() as db:
        participant = await db.get(MatchPlayer, (game_id, player_id))
        record = await db.get(MatchRecord, game_id) if participant else None
    if record is not None:
        replay = MatchReplay.model_validate(record.replay)
        return FinishedTable(
            len(replay.seats),
            replay.mode,
            bool(replay.admission and replay.admission.finals),
        )
    # Finished but not archived yet: the live state still names the seats.
    state = await MatchRepository(platform).get(game_id)
    if state is None or not any(seat.player_id == player_id for seat in state.seats):
        raise _missing()
    if state.status != "finished":
        raise AppError(409, "game_not_finished", "The match is still in progress")
    return FinishedTable(
        len(state.seats), state.mode, bool(state.admission and state.admission.finals)
    )
