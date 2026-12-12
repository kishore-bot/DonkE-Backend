import logging

from fastapi import APIRouter, Request, Response

from app.core.dependencies import PlatformDep
from app.core.rate_limit import client_host, limit
from app.modules.identity.dependencies import CurrentPlayer, Google, PlayerWrites
from app.modules.identity.schemas.auth import (
    GoogleSignIn,
    RefreshRequest,
    SessionTokens,
)
from app.modules.identity.schemas.profile import Profile, ProfileUpdate
from app.modules.identity.schemas.play_setup import PlaySetup, SavePlaySetup
from app.modules.identity.services.identity import IdentityService
from app.modules.lobby.dependencies import Lobby
from app.modules.progression.services.play_setup import player_setup

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["Identity"])


@router.post("/google")
async def google_sign_in(
    body: GoogleSignIn,
    request: Request,
    response: Response,
    platform: PlatformDep,
    verifier: Google,
) -> SessionTokens:
    await limit(platform, "google", client_host(request), 15, 60)
    response.headers["Cache-Control"] = "no-store"
    return await IdentityService(platform).sign_in(await verifier.verify(body.id_token))


@router.post("/refresh")
async def refresh(
    body: RefreshRequest, request: Request, response: Response, platform: PlatformDep
) -> SessionTokens:
    await limit(platform, "refresh", client_host(request), 60, 60)
    response.headers["Cache-Control"] = "no-store"
    return await IdentityService(platform).refresh(body.refresh_token)


@router.get("/me")
async def profile(principal: CurrentPlayer) -> Profile:
    return principal.profile


@router.get("/me/play-setup")
async def get_play_setup(
    principal: CurrentPlayer, platform: PlatformDep, response: Response
) -> PlaySetup:
    response.headers["Cache-Control"] = "no-store"
    async with platform.sessions.begin() as db:
        return await player_setup(db, principal.profile.id)


@router.put("/me/play-setup", dependencies=PlayerWrites)
async def save_play_setup(
    body: SavePlaySetup,
    principal: CurrentPlayer,
    platform: PlatformDep,
    lobby: Lobby,
) -> PlaySetup:
    async with platform.sessions.begin() as db:
        setup = await player_setup(db, principal.profile.id, body)
    # Best effort: a failed refresh only means the next join carries the pick.
    try:
        await lobby.set_character(principal.profile.id, setup.character_id)
    except Exception:
        logger.warning("seat character refresh failed", exc_info=True)
    return setup


@router.patch("/me")
async def update_profile(
    body: ProfileUpdate, principal: CurrentPlayer, platform: PlatformDep
) -> Profile:
    return await IdentityService(platform).update_profile(principal, body)


@router.post("/logout", status_code=204)
async def logout(principal: CurrentPlayer, platform: PlatformDep) -> None:
    await IdentityService(platform).logout(principal)
