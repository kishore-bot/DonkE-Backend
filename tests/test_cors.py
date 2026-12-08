import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.core.errors import AppError
from app.main import create_app
from app.modules.matches.services import socket_tickets

LOCAL = "http://localhost:3000"


def preflight(client: TestClient, origin: str):
    return client.options(
        "/api/v1/notice",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )


def test_listed_origins_may_call_the_api_without_credentials():
    settings = Settings(
        _env_file=None, cors_allowed_origins=f"{LOCAL}, http://localhost:8080"
    )
    with TestClient(create_app(settings)) as client:
        allowed = preflight(client, LOCAL)
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-origin"] == LOCAL
        assert "authorization" in allowed.headers["access-control-allow-headers"]
        assert "access-control-allow-credentials" not in allowed.headers
        read = client.get("/api/v1/notice", headers={"Origin": LOCAL})
        assert read.headers["access-control-allow-origin"] == LOCAL
        denied = preflight(client, "https://evil.example")
        assert "access-control-allow-origin" not in denied.headers


def test_no_origins_means_no_cors_headers():
    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.get("/api/v1/notice", headers={"Origin": LOCAL})
        assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize("value", ["*", "localhost:3000", "http://a.example/path"])
def test_only_exact_web_origins_are_accepted(value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, cors_allowed_origins=value)


def test_match_sockets_accept_listed_origins_only(monkeypatch):
    principal = SimpleNamespace(profile=SimpleNamespace(id=uuid4()), session_id=uuid4())
    storage: dict[str, str] = {}

    async def store(key, value, *, ex):
        storage[key] = value

    async def consume(key):
        return storage.pop(key, None)

    site = "https://play.example"
    platform = SimpleNamespace(
        settings=SimpleNamespace(
            redis_prefix="test", public_base_url=site, cors_allowed_origins=[LOCAL]
        ),
        redis=SimpleNamespace(set=store, getdel=consume),
    )
    monkeypatch.setattr(
        socket_tickets,
        "IdentityService",
        lambda _: SimpleNamespace(active_session=AsyncMock(return_value=principal)),
    )

    async def attempt(origin: str):
        game = uuid4()
        ticket = await socket_tickets.issue(platform, game, principal)
        protocols = [socket_tickets.PROTOCOL, "ticket." + ticket]
        return await socket_tickets.redeem(platform, game, protocols, [origin], site)

    assert asyncio.run(attempt(LOCAL)) is principal
    assert asyncio.run(attempt(site)) is principal
    with pytest.raises(AppError):
        asyncio.run(attempt("https://evil.example"))
