from typing import Any

from app.core.errors import AppError
from app.modules.identity.schemas.profile import Language

# Templates carry all game facts. Gemini may only choose a reaction from a fixed list.
MOMENTS = {
    "en": (
        "Seat {actor} cut. Seat {receiver} picked up {count} cards.",
        "Seat {actor} escaped.",
        "The match is over.",
    ),
}


REACTIONS = {
    "en": {"bright": "What a moment!", "calm": "Well played."},
}


def moment(events: list[dict[str, Any]], language: Language) -> tuple[str, str]:
    templates = MOMENTS[language]
    cut = next((event for event in events if event["event"] == "vettu"), None)
    if cut is not None:
        return "vettu", templates[0].format(
            actor=cut["cutter"] + 1,
            receiver=cut["receiver"] + 1,
            count=len(cut["pile"]),
        )
    escaped = next(
        (event for event in events if event["event"] == "player_escaped"), None
    )
    if escaped is not None:
        return "escape", templates[1].format(actor=escaped["seat"] + 1)
    if any(event["event"] == "game_finished" for event in events):
        return "finished", templates[2]
    raise AppError(404, "commentary_not_found", "This turn has no commentary moment")
