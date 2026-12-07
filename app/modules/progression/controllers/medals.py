from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Response

from app.core.dependencies import PlatformDep
from app.modules.identity.dependencies import CurrentPlayer, PlayerWrites
from app.modules.progression.schemas.medals import MedalShop
from app.modules.progression.schemas.arcs import ArcView
from app.modules.progression.services.arcs import arc_view
from app.modules.progression.services.medals import open_shops, redeem

router = APIRouter()


@router.get("/events/medals")
async def medal_events(
    player: CurrentPlayer, platform: PlatformDep, response: Response
) -> list[MedalShop]:
    response.headers["Cache-Control"] = "no-store"
    async with platform.sessions() as db:
        return await open_shops(db, player.profile.id, datetime.now(UTC))


@router.post("/events/{season_id}/offers/{sku}/redeem", dependencies=PlayerWrites)
async def redeem_offer(
    season_id: UUID,
    sku: Annotated[str, Path(min_length=1, max_length=80)],
    player: CurrentPlayer,
    platform: PlatformDep,
) -> MedalShop:
    async with platform.sessions.begin() as db:
        return await redeem(db, season_id, player.profile.id, sku, datetime.now(UTC))


@router.get("/campaign/me")
async def campaign_progress(
    player: CurrentPlayer, platform: PlatformDep, response: Response
) -> ArcView:
    response.headers["Cache-Control"] = "no-store"
    async with platform.sessions() as db:
        return await arc_view(db, player.profile.id)
