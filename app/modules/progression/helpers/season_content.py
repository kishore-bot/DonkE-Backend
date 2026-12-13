from typing import Literal

from app.modules.game.schemas.story import StoryRoute
from app.modules.progression.schemas.content import CharacterPreview, SeasonPack

# A published key always resolves to the same content. Edits get a new key.
PACKS = {
    "grimoire-awakening-v1": SeasonPack(
        anime_id="grimoire-awakening",
        title="Grimoire Awakening",
        description="Choose a duelist from the grimoire squad.",
        cast=(
            CharacterPreview(
                id="ashblade",
                name="Ashblade",
                title="Crimson duelist",
                stage_theme="crimson",
                model_url="/models/crimson.glb",
            ),
            CharacterPreview(
                id="stormscribe",
                name="Stormscribe",
                title="Tempest duelist",
                stage_theme="tempest",
                model_url="/models/tempest.glb",
            ),
        ),
    ),
    "skybound-voyage-v1": SeasonPack(
        anime_id="skybound-voyage",
        title="Skybound Voyage",
        description="Meet the crew charting a course through the storm.",
        cast=(
            CharacterPreview(
                id="gale",
                name="Gale",
                title="Storm navigator",
                stage_theme="tempest",
                model_url="/models/tempest.glb",
            ),
        ),
    ),
}


def rigged_pack(key: str, routes: tuple[StoryRoute, ...]) -> SeasonPack:
    pack = PACKS[key]
    return pack.model_copy(
        update={
            "routes": routes,
            "cast": tuple(
                character.model_copy(
                    update={"model_url": f"/models/{character.stage_theme}-rig-v1.glb"}
                )
                for character in pack.cast
            ),
        }
    )


PACKS["grimoire-awakening-v2"] = rigged_pack("grimoire-awakening-v1", ("seal",))


PACKS["skybound-voyage-v2"] = rigged_pack("skybound-voyage-v1", ("reef", "storm"))


def royal_cast(
    id: str, name: str, title: str, theme: Literal["crimson", "tempest"]
) -> CharacterPreview:
    # The bundled rig is the fallback; the scene endpoint serves the bucket rig.
    return CharacterPreview(
        id=id,
        name=name,
        title=title,
        stage_theme=theme,
        model_url=f"/models/{theme}-rig-v1.glb",
    )


PACKS["royal-trials-v1"] = SeasonPack(
    anime_id="royal-knights-trials",
    title="Royal Knights Trials",
    description="Earn your seat at the royal table. When the final bell rings, watch the empty chair.",
    cast=(
        royal_cast("asta", "Asta", "Anti-magic duelist", "crimson"),
        royal_cast("yuno", "Yuno", "Wind mage", "tempest"),
        royal_cast("noelle", "Noelle", "Water royal", "tempest"),
        royal_cast("langris", "Langris", "Spatial prodigy", "crimson"),
        royal_cast("finral", "Finral", "Spatial courier", "tempest"),
        royal_cast("mimosa", "Mimosa", "Plant healer", "tempest"),
    ),
    routes=("storm", "reef", "seal"),
)


# The whole Black Clover story in one season, ending in the Wizard King finals.
# It casts the same duelists as the trials, so it shares their rigs.
PACKS["black-clover-s1"] = SeasonPack(
    anime_id="black-clover",
    title="Road to Wizard King",
    description="Clear the whole story, earn your place online, then play for the title.",
    cast=PACKS["royal-trials-v1"].cast,
    routes=("storm", "reef", "seal"),
)


# How long a packed season runs. A pack not listed here runs PACK_DAYS.
PACK_DAYS = 21
LONG_PACKS = {"black-clover-s1": 28}


def pack_days(key: str) -> int:
    return LONG_PACKS.get(key, PACK_DAYS)


def pack_weeks(key: str) -> int:
    """Weeks in a packed season, and so the most streak stars it can give."""
    return pack_days(key) // 7


# Original playable heroes, free for every player and independent of any season pack.
def hero(id: str, name: str, title: str, theme: Literal["crimson", "tempest"]):
    return CharacterPreview(
        id=id,
        name=name,
        title=title,
        stage_theme=theme,
        model_url=f"/models/{theme}-rig-v1.glb",
        free=True,
    )


HEROES = (
    hero("spade-shadow", "Spade Shadow", "Shadow grimoire knight", "tempest"),
    hero("heart-flame", "Heart Flame", "Flame duelist", "crimson"),
    hero("diamond-crystal", "Diamond Crystal", "Crystal mage", "tempest"),
    hero("club-thorn", "Club Thorn", "Thorn ranger", "crimson"),
)
HERO_IDS = frozenset(item.id for item in HEROES)
