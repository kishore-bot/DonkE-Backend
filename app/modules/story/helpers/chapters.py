from app.core.errors import AppError
from app.modules.game.schemas.story import StoryRoute
from app.modules.story.dto.chapter import Chapter

OPENING_CHAPTER = "trial"


CHAPTERS: dict[str, tuple[Chapter, ...]] = {
    "grimoire-awakening-v1": (
        Chapter(OPENING_CHAPTER, 1, "Arena Trial", "The Arena Keeper", 5, 20, 40),
        Chapter(
            "rival",
            2,
            "Grimoire Rivalry",
            "The Rune Tactician",
            13,
            20,
            35,
            OPENING_CHAPTER,
        ),
        Chapter(
            "finale", 3, "Awakening Trial", "The Hollow Warden", 37, 30, 55, "rival"
        ),
    ),
    "skybound-voyage-v1": (
        Chapter(OPENING_CHAPTER, 1, "Deck Trial", "The Storm Captain", 41, 20, 40),
        Chapter(
            "rival",
            2,
            "Crosswind Duel",
            "The Tide Navigator",
            61,
            20,
            35,
            OPENING_CHAPTER,
        ),
        Chapter(
            "finale", 3, "Eye of the Storm", "The Gale Warden", 83, 30, 55, "rival"
        ),
    ),
}


CHAPTERS["grimoire-awakening-v2"] = CHAPTERS["grimoire-awakening-v1"]


CHAPTERS["skybound-voyage-v2"] = CHAPTERS["skybound-voyage-v1"]


# Each trial fixes its route, so the objective in the script is the one played.
CHAPTERS["royal-trials-v1"] = (
    Chapter(
        OPENING_CHAPTER, 1, "Room at the Table", "Sekke", 101, 20, 40, route="storm"
    ),
    Chapter(
        "rival",
        2,
        "Half a Step Apart",
        "Langris",
        127,
        20,
        35,
        OPENING_CHAPTER,
        route="reef",
    ),
    Chapter("finale", 3, "The Last Bell", "Zora", 149, 30, 55, "rival", route="seal"),
)


def _chain(*rows: tuple[str, int, str, str, StoryRoute, int]) -> tuple[Chapter, ...]:
    """Chapters that unlock one after another, each on its own fixed deal and route.

    A row is (id, act, title, rival, route, seed). The last chapter of an act
    pays double coins. Story points stay low so the online matches still matter.
    """
    chapters: list[Chapter] = []
    for index, (key, act, title, rival, route, seed) in enumerate(rows):
        closes_act = index + 1 == len(rows) or rows[index + 1][1] != act
        chapters.append(
            Chapter(
                key,
                act,
                title,
                rival,
                seed,
                30 if closes_act else 15,
                10,
                chapters[-1].id if chapters else None,
                route,
            )
        )
    return tuple(chapters)


# The clients match their dialogue to these ids, so a released id never changes.
# The first is OPENING_CHAPTER, which awakening progress depends on.
CHAPTERS["black-clover-s1"] = _chain(
    # Act 1: Asta, then Yuno.
    (OPENING_CHAPTER, 1, "The Grimoire and the Chains", "Revchi", "reef", 201),
    ("asta_exam", 1, "The Magic Knights Exam", "Sekke", "storm", 1002),
    ("asta_saussy", 1, "Trouble in Saussy", "Heath", "reef", 1007),
    ("asta_dungeon", 1, "The Dungeon", "Mars", "storm", 1017),
    ("yuno_night", 1, "The Night in Hage", "Revchi", "reef", 1011),
    ("yuno_candidate", 1, "The Golden Candidate", "Salim", "storm", 206),
    ("yuno_place", 1, "Earn Your Place", "Klaus", "reef", 1015),
    ("yuno_dungeon", 1, "Yuno\u2019s Dungeon", "Lotus", "storm", 1024),
    # Act 2: Eye of the Midnight Sun, then the Royal Knights Trials.
    ("capital_after_dark", 2, "Capital After Dark", "Rades", "reef", 2004),
    ("temple_current", 2, "The Temple Current", "Vetto", "storm", 2008),
    ("witches_red_thread", 2, "The Red Thread", "Witch Queen", "reef", 211),
    ("chronicle_trial", 2, "Room at the Table", "Sekke", "storm", 2012),
    ("chronicle_rival", 2, "Half a Step Apart", "Langris", "reef", 213),
    ("chronicle_finale", 2, "The Last Bell", "Zora", "seal", 2000),
    # Act 3: Elf Reincarnation, then the Spade Kingdom Raid.
    ("ink_at_roll_call", 3, "Ink at Roll Call", "Klaus", "storm", 215),
    ("hold_the_door", 3, "Hold the Door", "Luck", "reef", 3001),
    ("bridge_of_two_names", 3, "Bridge of Two Names", "Langris", "storm", 3005),
    ("names_in_the_margin", 3, "Names in the Margin", "Patri", "seal", 218),
    ("heart_under_siege", 3, "Heart Under Siege", "Vanica", "reef", 3012),
    ("captains_taken", 3, "The Empty Captain\u2019s Seat", "Zenon", "storm", 3014),
    ("equal_terms", 3, "On Equal Terms", "Liebe", "reef", 3018),
    ("spade_resistance", 3, "Lights Beneath the Snow", "Spade Guard", "storm", 3016),
    ("union_at_the_gate", 3, "Union at the Gate", "Lilith", "seal", 3000),
    ("curse_below_the_gate", 3, "The Curse Below the Gate", "Vanica", "reef", 3021),
    ("star_against_bone", 3, "A Star Through the Bone", "Zenon", "storm", 3024),
    ("dawn_over_spade", 3, "Dawn Over Spade", "Lucifero", "seal", 226),
)


def chapter_for(pack: str, chapter_id: str = OPENING_CHAPTER) -> Chapter:
    chapter = next(
        (entry for entry in CHAPTERS.get(pack, ()) if entry.id == chapter_id), None
    )
    if chapter is None:
        raise AppError(404, "chapter_not_found", "This story chapter is unavailable")
    return chapter
