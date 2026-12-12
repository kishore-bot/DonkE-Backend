"""A season's finals: qualification, finals results and the title.

The caller supplies the season, so this module never decides which one is
running."""

from datetime import datetime, timedelta
from fractions import Fraction
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.identity.models.player import Player
from app.modules.identity.repositories.players import profiles
from app.modules.progression.helpers.finals import (
    FINALS,
    SCORE_UNIT,
    FinalsRules,
    match_score,
)
from app.modules.progression.models.finals_player import FinalsPlayer
from app.modules.progression.models.season import Season
from app.modules.progression.models.season_player import SeasonPlayer
from app.modules.progression.repositories.economy import own
from app.modules.progression.repositories.story_clears import cleared_chapters
from app.modules.progression.schemas.analytics import MatchAnalytics
from app.modules.progression.schemas.finals import (
    Champion,
    FinalsStanding,
    FinalsView,
)
from app.modules.story.helpers.chapters import CHAPTERS

# Outcomes that count as a played finals match.
FINISHED = {"donkey", "all_safe", "time_limit"}


def rules_for(season: Season | None) -> FinalsRules | None:
    if season is None or season.pack_key is None:
        return None
    return FINALS.get(season.pack_key)


def window(season: Season, rules: FinalsRules) -> tuple[datetime, datetime]:
    return season.ends_at - timedelta(days=rules.days), season.ends_at


def is_open(season: Season, rules: FinalsRules, now: datetime) -> bool:
    opens, closes = window(season, rules)
    return opens <= now < closes and season.closed_at is None


async def qualifies(
    db: AsyncSession, season: Season, rules: FinalsRules, player: UUID
) -> bool:
    """The whole story cleared and enough points earned against people."""
    progress = await db.get(SeasonPlayer, (season.id, player))
    if progress is None or progress.online_points < rules.online_points:
        return False
    assert season.pack_key is not None
    story = {chapter.id for chapter in CHAPTERS[season.pack_key]}
    return story <= await cleared_chapters(db, season.id, player)


async def is_finalist(
    db: AsyncSession, season: Season | None, player: UUID, now: datetime
) -> bool:
    rules = rules_for(season)
    if season is None or rules is None or not is_open(season, rules, now):
        return False
    return await qualifies(db, season, rules, player)


async def require_finalist(
    db: AsyncSession, season: Season | None, player: UUID, now: datetime
) -> None:
    rules = rules_for(season)
    if season is None or rules is None or not is_open(season, rules, now):
        raise AppError(409, "finals_closed", "The finals are not open")
    if not await qualifies(db, season, rules, player):
        raise AppError(
            403,
            "finalists_only",
            "Clear the story and earn your online points to join the finals",
        )


async def admits(
    db: AsyncSession,
    season: Season | None,
    players: list[UUID | None],
    now: datetime,
) -> bool:
    """Whether this table may start as a finals match. `players` holds one
    entry per seat, None for a bot."""
    rules = rules_for(season)
    if rules is None or not 2 <= len(players) <= rules.max_seats:
        return False
    for player in players:
        if player is None or not await is_finalist(db, season, player, now):
            return False
    return True


async def record_match(
    db: AsyncSession, season_id: UUID, analytics: MatchAnalytics
) -> None:
    """Add one finished finals match. Settlement calls this once per match."""
    if analytics.outcome.get("reason") not in FINISHED:
        return
    seats = sorted(
        (seat.player_id, seat.seat)
        for seat in analytics.seats
        if seat.player_id is not None
    )
    known = await profiles(db, [player for player, _ in seats])
    for player, index in seats:
        if player not in known:
            continue
        seat = analytics.seats[index]
        # A seat a bot took over earns nothing, however the bot finished.
        place = None if seat.forfeited else seat.place
        score = match_score(len(analytics.seats), place)
        first = int(place == 1)
        row = insert(FinalsPlayer).values(
            season_id=season_id,
            player_id=player,
            played=1,
            score=score,
            firsts=first,
        )
        await db.execute(
            row.on_conflict_do_update(
                index_elements=[FinalsPlayer.season_id, FinalsPlayer.player_id],
                set_={
                    "played": FinalsPlayer.played + 1,
                    "score": FinalsPlayer.score + score,
                    "firsts": FinalsPlayer.firsts + first,
                },
            )
        )


def average(row: FinalsPlayer) -> Fraction:
    return Fraction(row.score, row.played * SCORE_UNIT) if row.played else Fraction()


async def results(
    db: AsyncSession, season: Season, rules: FinalsRules
) -> list[tuple[tuple, FinalsPlayer, str]]:
    """Finals records, best first, each with its ranking key: enough matches,
    then average, first places, matches and online points."""
    rows = await db.execute(
        select(FinalsPlayer, SeasonPlayer.online_points, Player.display_name)
        .join(Player, (Player.id == FinalsPlayer.player_id) & Player.active)
        .join(
            SeasonPlayer,
            (SeasonPlayer.season_id == FinalsPlayer.season_id)
            & (SeasonPlayer.player_id == FinalsPlayer.player_id),
        )
        .where(FinalsPlayer.season_id == season.id)
    )
    ranked = [
        (
            (
                row.played >= rules.min_matches,
                average(row),
                row.firsts,
                row.played,
                online,
            ),
            row,
            name,
        )
        for row, online, name in rows
    ]
    ranked.sort(key=lambda entry: entry[0], reverse=True)
    return ranked


async def crown(db: AsyncSession, season: Season) -> None:
    """Award the season's title. A sole qualifier takes it unopposed.
    Otherwise it goes to the best ranked record, shared only by players level
    on every part of the ranking. Nobody ranked means no title."""
    rules = rules_for(season)
    if rules is None:
        return
    candidates = await db.scalars(
        select(SeasonPlayer.player_id)
        .join(Player, (Player.id == SeasonPlayer.player_id) & Player.active)
        .where(
            SeasonPlayer.season_id == season.id,
            SeasonPlayer.online_points >= rules.online_points,
        )
        .order_by(SeasonPlayer.player_id)
    )
    qualified = [
        player
        for player in candidates.all()
        if await qualifies(db, season, rules, player)
    ]
    winners = qualified
    if len(qualified) > 1:
        ranked = [
            (key, row.player_id)
            for key, row, _ in await results(db, season, rules)
            if key[0] and row.player_id in qualified
        ]
        winners = [player for key, player in ranked if key == ranked[0][0]]
    for player in winners:
        row = insert(FinalsPlayer).values(
            season_id=season.id, player_id=player, champion=True
        )
        await db.execute(
            row.on_conflict_do_update(
                index_elements=[FinalsPlayer.season_id, FinalsPlayer.player_id],
                set_={"champion": True},
            )
        )
        await own(db, player, f"season:{season.id}:wizard_king")


async def view(
    db: AsyncSession, season: Season | None, player: UUID, now: datetime
) -> FinalsView:
    rules = rules_for(season)
    if season is None or rules is None:
        raise AppError(404, "finals_not_found", "This season has no finals")
    assert season.pack_key is not None
    progress = await db.get(SeasonPlayer, (season.id, player))
    story = {chapter.id for chapter in CHAPTERS[season.pack_key]}
    opens, closes = window(season, rules)
    return FinalsView(
        title=rules.title,
        opens_at=opens,
        closes_at=closes,
        open=is_open(season, rules, now),
        online_points=progress.online_points if progress else 0,
        online_target=rules.online_points,
        chapters_cleared=len(story & await cleared_chapters(db, season.id, player)),
        chapters_total=len(story),
        qualified=await qualifies(db, season, rules, player),
        min_matches=rules.min_matches,
        standings=[
            FinalsStanding(
                player_id=row.player_id,
                display_name=name,
                played=row.played,
                average=float(key[1]),
                firsts=row.firsts,
                ranked=key[0],
                champion=row.champion,
            )
            for key, row, name in await results(db, season, rules)
        ],
    )


async def champions(db: AsyncSession) -> list[Champion]:
    """Every title holder, newest season first."""
    rows = await db.execute(
        select(Season, FinalsPlayer.player_id, Player.display_name)
        .join(FinalsPlayer, FinalsPlayer.season_id == Season.id)
        .join(Player, (Player.id == FinalsPlayer.player_id) & Player.active)
        .where(FinalsPlayer.champion)
        .order_by(Season.ends_at.desc(), FinalsPlayer.player_id)
        .limit(100)
    )
    return [
        Champion(
            season_id=season.id, title=rules.title, player_id=player, display_name=name
        )
        for season, player, name in rows
        if (rules := rules_for(season)) is not None
    ]
