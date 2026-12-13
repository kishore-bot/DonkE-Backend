"""Server-authoritative seasonal points, medal spending and character equipment."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.modules.identity.models.player import Player
from app.modules.progression.helpers.calendar import CLAIM_GRACE, claim_deadline
from app.modules.progression.models.cosmetic import Cosmetic
from app.modules.progression.models.medals import (
    CampaignJournal,
    MedalAccount,
    MedalEntry,
)
from app.modules.progression.models.season import Season
from app.modules.progression.models.season_character import SeasonCharacter
from app.modules.progression.repositories.economy import credit, own, wallet_lock
from app.modules.progression.schemas.medals import MedalOffer, MedalShop
from app.modules.progression.services.play_setup import cast_ids, chosen_character


async def event_hero(db: AsyncSession, player: UUID, season: UUID) -> str | None:
    journal = await db.get(CampaignJournal, player)
    if journal:
        return journal.active
    profile = await db.get(Player, player)
    online = (
        chosen_character(
            profile, season, cast_ids(await db.get(Season, season))
        )
        if profile
        else None
    )
    if online:
        return online
    choice = await db.get(SeasonCharacter, (season, player))
    return choice.character_id if choice else None


async def record_game(
    db: AsyncSession,
    season: Season | None,
    player: UUID,
    game: UUID,
    character: str | None,
    finished: datetime,
) -> None:
    if (
        not season
        or not season.pack_key
        or not season.starts_at <= finished < season.ends_at
    ):
        return
    await wallet_lock(db, player)
    key = (season.id, player)
    ref = "game:" + str(game)
    if await db.get(MedalEntry, (*key, ref)):
        return
    row = await db.get(MedalAccount, key)
    if row is None:
        row = MedalAccount(season_id=season.id, player_id=player, points=0, medals=0)
        db.add(row)
    row.points += 1
    gain = 3 if row.points % 3 == 0 else 1
    if character:
        row.character_id = character
        if await db.get(MedalEntry, (*key, "buy:charm:" + character)):
            gain += 1
    row.medals += gain
    db.add(
        MedalEntry(season_id=season.id, player_id=player, reference=ref, medals=gain)
    )


async def shop(db: AsyncSession, season: Season, player: UUID) -> MedalShop:
    key = (season.id, player)
    row = await db.get(MedalAccount, key)
    hero = await event_hero(db, player, season.id) or (
        row.character_id if row else None
    )
    points = row.points if row else 0
    purse = await db.get(MedalEntry, (*key, "buy:purse"))
    offers = [
        MedalOffer(sku="purse", title="10 coins", price=1, owned=purse is not None)
    ]
    if hero:
        signature = f"signature:{hero}:emote"
        charm = "charm:" + hero
        offers.extend(
            [
                MedalOffer(
                    sku=signature,
                    title=hero.title() + " signature emote",
                    price=3,
                    owned=await db.get(Cosmetic, (player, signature)) is not None,
                ),
                MedalOffer(
                    sku=charm,
                    title=hero.title() + " medal charm",
                    price=4,
                    owned=await db.get(MedalEntry, (*key, "buy:" + charm)) is not None,
                ),
            ]
        )
    return MedalShop(
        season_id=season.id,
        title=season.theme,
        ends_at=season.ends_at,
        redeem_until=claim_deadline(season.ends_at),
        points=points,
        medals=row.medals if row else 0,
        bonus_in=3 - points % 3,
        character_id=hero,
        offers=offers,
    )


async def open_shops(db: AsyncSession, player: UUID, now: datetime) -> list[MedalShop]:
    seasons = await db.scalars(
        select(Season)
        .where(
            Season.pack_key.is_not(None),
            Season.starts_at <= now,
            Season.ends_at > now - CLAIM_GRACE,
        )
        .order_by(Season.starts_at.desc())
    )
    return [await shop(db, season, player) for season in seasons]


async def redeem(
    db: AsyncSession, season_id: UUID, player: UUID, sku: str, now: datetime
) -> MedalShop:
    season = await db.get(Season, season_id, with_for_update={"read": True})
    if (
        not season
        or not season.pack_key
        or not season.starts_at <= now < claim_deadline(season.ends_at)
    ):
        raise AppError(409, "event_closed", "This medal shop is closed.")
    wallet = await wallet_lock(db, player)
    current = await shop(db, season, player)
    offer = next((item for item in current.offers if item.sku == sku), None)
    if not offer:
        raise AppError(
            409, "offer_unavailable", "Choose an offer for your current character."
        )
    if offer.owned:
        return current
    if sku.startswith("charm:") and now >= season.ends_at:
        raise AppError(
            409, "earning_ended", "The earning period for this charm has ended."
        )
    row = await db.get(MedalAccount, (season.id, player))
    if not row or row.medals < offer.price:
        raise AppError(
            409, "insufficient_medals", "Complete more games to earn medals."
        )
    row.medals -= offer.price
    db.add(
        MedalEntry(
            season_id=season.id,
            player_id=player,
            reference="buy:" + sku,
            medals=-offer.price,
        )
    )
    if sku == "purse":
        await credit(db, wallet, f"event-purse:{season.id}:{player}", "event", 10)
    elif sku.endswith(":emote"):
        await own(db, player, sku)
    await db.flush()
    return await shop(db, season, player)


async def exchange_expired(db: AsyncSession, now: datetime) -> int:
    """Settle a bounded batch; wallet locks also serialize late match settlements."""
    keys = (
        await db.execute(
            select(MedalAccount.season_id, MedalAccount.player_id)
            .join(Season, MedalAccount.season_id == Season.id)
            .where(Season.ends_at <= now - CLAIM_GRACE, MedalAccount.medals > 0)
            .order_by(MedalAccount.player_id, MedalAccount.season_id)
            .limit(100)
        )
    ).all()
    exchanged = 0
    for season, player in keys:
        wallet = await wallet_lock(db, player)
        account = await db.get(MedalAccount, (season, player))
        if not account or not account.medals:
            continue
        ref = f"exchange:{account.points}"
        amount = account.medals
        if await credit(db, wallet, f"{ref}:{season}:{player}", "event", amount):
            db.add(
                MedalEntry(
                    season_id=season, player_id=player, reference=ref, medals=-amount
                )
            )
            account.medals = 0
            exchanged += 1
    return exchanged
