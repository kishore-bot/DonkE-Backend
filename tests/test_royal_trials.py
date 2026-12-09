import asyncio
import re
from datetime import UTC, datetime, timedelta

import pytest
from fake_storage import MemoryStore
from fastapi.testclient import TestClient
from sqlalchemy import delete
from test_online import TestGoogle, headers, sign_in
from test_online import settings as settings  # noqa: PLC0414

from app.core.platform import open_platform
from app.main import create_app
from app.modules.progression.helpers.catalog import CATALOG
from app.modules.progression.helpers.season_content import PACKS
from app.modules.progression.models.season import Season
from app.modules.progression.schemas.seasons import SeasonCreate
from app.modules.progression.services.seasons import create_season
from app.modules.story import dependencies as story_clock
from app.modules.story.helpers.chapters import CHAPTERS
from app.modules.story.helpers.pack_assets import PACK_ASSETS, PACK_RIGS

PACK = "royal-trials-v1"


def test_every_bucket_key_is_content_addressed_under_its_pack():
    for pack, assets in PACK_ASSETS.items():
        for asset_id, key in assets.items():
            assert re.fullmatch(
                rf"seasons/{re.escape(pack)}/[a-z_]+/{re.escape(asset_id)}-[0-9a-f]{{64}}\.(glb|webp|webm)",
                key,
            ), key


def test_the_royal_pack_has_a_bucket_rig_and_a_set_route_for_each_entry():
    cast = {character.id for character in PACKS[PACK].cast}
    assert set(PACK_RIGS[PACK]) == cast
    assert all(rig in PACK_ASSETS[PACK] for rig in PACK_RIGS[PACK].values())
    routes = [chapter.route for chapter in CHAPTERS[PACK]]
    assert routes == ["storm", "reef", "seal"]
    assert set(routes) == set(PACKS[PACK].routes)
    skins = {sku for sku, item in CATALOG.items() if item.slot == "card_skin"}
    assert {sku for sku in PACK_ASSETS[PACK] if sku.endswith("_skin")} == skins


@pytest.mark.integration
def test_royal_trials_serve_bucket_media_and_hold_each_chapter_to_its_route(
    settings, monkeypatch
):
    now = datetime(2065, 1, 5, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(story_clock, "datetime", Clock)

    async def provision():
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            season = await create_season(
                db,
                SeasonCreate(
                    theme=PACK,
                    pack_key=PACK,
                    starts_at=now - timedelta(days=1),
                    ends_at=now + timedelta(days=20),
                    reason="Test the royal trials",
                ),
            )
            return season.id

    async def clean(season):
        async with open_platform(settings) as platform, platform.sessions.begin() as db:
            await db.execute(delete(Season).where(Season.id == season))

    season = asyncio.run(provision())
    store = MemoryStore()
    try:
        with TestClient(
            create_app(settings, TestGoogle(), storage=store),
            base_url="https://testserver",
        ) as client:
            player = headers(sign_in(client))
            chapters = client.get(
                f"/api/v1/seasons/{season}/story/chapters", headers=player
            ).json()
            assert [chapter["title"] for chapter in chapters] == [
                "Room at the Table",
                "Half a Step Apart",
                "The Last Bell",
            ]

            def begin(status=201, **values):
                response = client.post(
                    "/api/v1/story/attempts",
                    headers=player,
                    json={"season_id": str(season), "chapter_id": "trial", **values},
                )
                assert response.status_code == status, response.text
                return response.json()

            begin(422, route="seal")
            assert begin()["objective"]["route"] == "storm"
            assert begin(route="storm")["objective"]["route"] == "storm"

            model = client.get(f"/api/v1/story/scenes/{PACK}/asta/model").json()
            rig = f"/api/v1/story/packs/{PACK}/assets/royal_asta_rig"
            assert model == {"model_url": rig}
            redirect = client.get(rig, follow_redirects=False)
            assert redirect.status_code == 307
            assert redirect.headers["location"] == (
                "https://objects.example/" + PACK_ASSETS[PACK]["royal_asta_rig"]
            )
            assert redirect.headers["cache-control"] == "private, max-age=240"
            missing = client.get(
                f"/api/v1/story/packs/{PACK}/assets/missing", follow_redirects=False
            )
            assert missing.status_code == 404

            catalog = client.get("/api/v1/store/catalog", headers=player).json()
            skin = next(
                item for item in catalog if item["sku"] == "asta_cinder_cut_skin"
            )
            assert skin["slot"] == "card_skin" and skin["price"] == 120
    finally:
        asyncio.run(clean(season))
