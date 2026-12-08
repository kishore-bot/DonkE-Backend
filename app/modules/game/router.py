from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from app.core.dependencies import OptionalPlatform
from app.core.errors import AppError, ErrorResponse
from app.core.platform import Platform
from app.core.rate_limit import client_host, limit
from app.modules.game.dependencies import AccessToken, Practice
from app.modules.game.dto.practice_session import EventAdmission, PracticeSession
from app.modules.game.schemas.practice import (
    PracticeCreated,
    PracticeHint,
    PracticePlayRequest,
    PracticeRequest,
)
from app.modules.game.schemas.views import GameUpdate
from app.modules.game.services.story_store import for_attempt
from app.modules.identity.dependencies import PlayerCredentials
from app.modules.identity.services.identity import IdentityService
from app.modules.progression.models.season import Season
from app.modules.progression.services.arcs import begin_arc, clear_arc
from app.modules.progression.services.medals import event_hero, record_game
from app.modules.progression.services.seasons import active_season

router = APIRouter(prefix="/api/v1/practice", tags=["Practice"])
AUTH_ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"model": ErrorResponse},
    404: {"model": ErrorResponse},
    422: {"model": ErrorResponse},
}


@router.post(
    "",
    status_code=201,
    responses={
        422: {"model": ErrorResponse},
        429: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def create_practice(
    body: PracticeRequest,
    request: Request,
    response: Response,
    service: Practice,
    credentials: PlayerCredentials,
    platform: OptionalPlatform,
) -> PracticeCreated:
    response.headers["Cache-Control"] = "no-store"
    event = None
    if credentials:
        if platform is None:
            raise AppError(503, "online_unavailable", "Account play is unavailable")
        principal = await IdentityService(platform).authenticate(
            credentials.credentials
        )
        owner = principal.profile.id
        async with platform.sessions.begin() as db:
            season = await active_season(db, datetime.now(UTC))
            if body.arc:
                await begin_arc(db, owner, body.arc, body.seats, body.level)
            season_id = season.id if season and season.pack_key else None
            hero = (
                body.arc.hero
                if body.arc
                else await event_hero(db, owner, season_id)
                if season_id
                else None
            )
            event = EventAdmission(season_id, owner, hero, body.arc)
            return await run_in_threadpool(
                service.create,
                body.seats,
                body.level,
                client_host(request),
                event=event,
            )
    return await run_in_threadpool(
        service.create, body.seats, body.level, client_host(request), event=event
    )


@router.get("/{game_id}", responses=AUTH_ERRORS)
async def get_practice(
    game_id: UUID,
    platform: OptionalPlatform,
    response: Response,
    token: AccessToken,
    service: Practice,
) -> GameUpdate:
    response.headers["Cache-Control"] = "no-store"
    store = for_attempt(platform, game_id, token)
    if store is not None:
        return await store.snapshot(game_id, token)
    session = service.repository.get(game_id, token)
    update = await run_in_threadpool(service.snapshot, game_id, token)
    await settle_finished(platform, session, game_id, update)
    return update


@router.get("/{game_id}/hint", responses={**AUTH_ERRORS, 429: {"model": ErrorResponse}})
async def hint(
    game_id: UUID,
    platform: OptionalPlatform,
    response: Response,
    token: AccessToken,
    service: Practice,
) -> PracticeHint:
    """The engine's view of your current choices. Practice only."""
    response.headers["Cache-Control"] = "no-store"
    store = for_attempt(platform, game_id, token)
    if store is not None and platform is not None:
        await limit(platform, "story_hint", str(game_id), 10, 60)
        return await store.hint(game_id, token)
    return await run_in_threadpool(service.hint, game_id, token)


@router.post(
    "/{game_id}/plays",
    responses={**AUTH_ERRORS, 409: {"model": ErrorResponse}},
)
async def play(
    game_id: UUID,
    body: PracticePlayRequest,
    platform: OptionalPlatform,
    response: Response,
    token: AccessToken,
    service: Practice,
) -> GameUpdate:
    response.headers["Cache-Control"] = "no-store"
    store = for_attempt(platform, game_id, token)
    if store is not None:
        return await store.play(game_id, token, body)
    session = service.repository.get(game_id, token)
    update = await run_in_threadpool(service.play, game_id, token, body)
    await settle_finished(platform, session, game_id, update)
    return update


@router.delete("/{game_id}", status_code=204, responses=AUTH_ERRORS)
async def leave_practice(
    game_id: UUID,
    platform: OptionalPlatform,
    token: AccessToken,
    service: Practice,
) -> Response:
    """Leave a match: its slot is free for the next one at once. Saved story
    duels keep their own lifetime and stay resumable."""
    if for_attempt(platform, game_id, token) is None:
        service.repository.abandon(game_id, token)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


async def settle_finished(
    platform: Platform | None,
    session: PracticeSession,
    game_id: UUID,
    update: GameUpdate,
) -> None:
    admission = session.event
    outcome = update.view.outcome
    if (
        not platform
        or not admission
        or not outcome
        or not session.finished_at
        or not session.reward_pending
    ):
        return
    async with platform.sessions.begin() as db:
        if admission.arc and (
            0 in update.view.escape_order or outcome.reason == "all_safe"
        ):
            await clear_arc(db, admission.player_id, admission.arc)
        season = (
            await db.get(Season, admission.season_id) if admission.season_id else None
        )
        await record_game(
            db,
            season,
            admission.player_id,
            game_id,
            admission.character_id,
            session.finished_at,
        )
    session.reward_pending = False
