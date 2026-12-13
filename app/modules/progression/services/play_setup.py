from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.identity.models.player import Player
from app.modules.identity.schemas.play_setup import PlaySetup, SavePlaySetup
from app.modules.progression.helpers.season_content import HERO_IDS, HEROES, PACKS
from app.modules.progression.models.season import Season
from app.modules.progression.services.seasons import active_season, lock_season_schedule


ONLINE_ROSTER = frozenset(
    {
        "asta",
        "yami",
        "nacht",
        "noelle",
        "finral",
        "magna",
        "luck",
        "gauche",
        "vanessa",
        "charmy",
        "gordon",
        "grey",
        "zora",
        "henry",
        "secre",
        "yuno",
        "mimosa",
        "william",
        "langris",
        "klaus",
        "shiren",
        "hamon",
        "alecdora",
        "letoile",
        "david",
        "julius",
        "sekke",
    }
)


def season_cast(season: Season | None):
    pack = PACKS.get(season.pack_key) if season and season.pack_key else None
    return (*(pack.cast if pack else ()), *HEROES)


def cast_ids(season: Season | None) -> frozenset[str]:
    return frozenset(item.id for item in season_cast(season))


def chosen_character(
    player: Player, season_id: UUID | None, cast: frozenset[str] = frozenset()
) -> str | None:
    """The stored online character while it is still valid for the season.

    Valid means: chosen in this season, in the permanent roster, or in this
    season's cast. A previous season's cast-only pick is not carried over.
    """
    chosen = player.online_character_id
    if chosen is None:
        return None
    if player.online_character_season_id == season_id:
        return chosen
    if chosen in ONLINE_ROSTER | HERO_IDS or chosen in cast:
        return chosen
    return None


async def player_setup(
    db: AsyncSession, player_id: UUID, change: SavePlaySetup | None = None
) -> PlaySetup:
    await lock_season_schedule(db, read=True)
    season = await active_season(db, datetime.now(UTC))
    season_id = season.id if season else None
    cast = season_cast(season)
    player = await db.get(Player, player_id, with_for_update=change is not None)
    if player is None or not player.active:
        raise AppError(403, "player_inactive", "This account is inactive")
    if change is not None:
        if change.season_id != season_id:
            raise AppError(
                409,
                "season_changed",
                "The season changed. Choose a character for the current season.",
            )
        if change.character_id not in ONLINE_ROSTER | HERO_IDS and not any(
            item.id == change.character_id for item in cast
        ):
            raise AppError(
                422,
                "online_character_invalid",
                "Choose a character from the current roster.",
            )
        if player.online_setup_required:
            if change.display_name is None or not change.display_name.isprintable():
                raise AppError(
                    422,
                    "display_name_required",
                    "Enter a username from 2 to 40 printable characters.",
                )
            player.display_name = change.display_name
            player.online_setup_required = False
        player.online_character_id = change.character_id
        player.online_character_season_id = season_id
    return PlaySetup(
        display_name=player.display_name,
        display_name_required=player.online_setup_required,
        character_id=chosen_character(
            player, season_id, frozenset(item.id for item in cast)
        ),
        season_id=season_id,
        season_title=season.theme if season else None,
        season_cast=cast,
    )


async def online_players(
    db: AsyncSession, player_ids: list[UUID]
) -> dict[UUID, Player]:
    rows = await db.scalars(
        select(Player).where(Player.id.in_(player_ids), Player.active.is_(True))
    )
    return {player.id: player for player in rows}


def has_online_setup(
    player: Player | None,
    season_id: UUID | None,
    cast: frozenset[str] = frozenset(),
) -> bool:
    return (
        player is not None
        and not player.online_setup_required
        and (season_id is None or chosen_character(player, season_id, cast) is not None)
    )


async def require_online_setup(
    db: AsyncSession, player_ids: list[UUID]
) -> dict[UUID, str | None]:
    """Refuse unfinished setups; return each player's current online character."""
    await lock_season_schedule(db, read=True)
    season = await active_season(db, datetime.now(UTC))
    season_id = season.id if season else None
    cast = cast_ids(season)
    players = await online_players(db, player_ids)
    if any(
        not has_online_setup(players.get(player_id), season_id, cast)
        for player_id in player_ids
    ):
        message = "Complete your player setup before playing online."
        if len(player_ids) > 1:
            message = "Everyone in the party must complete their online setup before queueing."
        raise AppError(409, "online_setup_required", message)
    return {
        player_id: chosen_character(players[player_id], season_id, cast)
        for player_id in player_ids
    }
