"""Gate the season media upload before its body is read.

FastAPI parses a multipart body before it resolves dependencies, so a check in
the handler runs only after the whole file has arrived.
"""

from collections.abc import Awaitable, Callable
from secrets import compare_digest

from fastapi import Request, Response
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.types import Message

from app.core.dependencies import get_platform
from app.core.errors import AppError
from app.modules.admin.dependencies import SESSION_COOKIE
from app.modules.story.helpers.media import MAX_AUDIO, MAX_MODEL

# The largest file plus room for the form fields and multipart framing.
MAX_UPLOAD_BODY = max(MAX_MODEL, MAX_AUDIO) + 64 * 1024


def too_large() -> AppError:
    return AppError(
        413, "media_too_large", "The file exceeds the scene asset size limit"
    )


async def authorize(request: Request) -> None:
    """Require an admin session and its CSRF token, from the headers alone."""
    await get_platform(request.app.state.platform)
    identity = await request.app.state.admin.current(
        request.cookies.get(SESSION_COOKIE)
    )
    if identity.admin.role != "admin":
        raise AppError(403, "admin_required", "Admin role required")
    csrf = request.headers.get("x-csrf-token")
    if csrf is None or not compare_digest(csrf.encode(), identity.csrf_token.encode()):
        raise AppError(403, "csrf_required", "Send a valid CSRF token")


class GuardedUploadRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            await authorize(request)
            declared = request.headers.get("content-length", "")
            if declared.isdigit() and int(declared) > MAX_UPLOAD_BODY:
                raise too_large()
            received = 0

            # A chunked body declares no length, so count it as it arrives.
            async def bounded() -> Message:
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > MAX_UPLOAD_BODY:
                    raise too_large()
                return message

            try:
                return await handle(Request(request.scope, bounded))
            except HTTPException:
                # FastAPI reports any failure while parsing a form as a 400.
                if received > MAX_UPLOAD_BODY:
                    raise too_large() from None
                raise

        return guarded
