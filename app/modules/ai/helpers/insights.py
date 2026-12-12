from xml.sax.saxutils import escape

from app.modules.ai.schemas.coaching import Situation
from app.modules.identity.schemas.profile import Language

MIN_SITUATION_DECISIONS = 5


def as_text(value: str | bytes) -> str:
    return value.decode() if isinstance(value, bytes) else value


SITUATION_NAMES: dict[Language, dict[Situation, str]] = {
    "en": {
        "leading": "leading a trick",
        "following": "following suit",
        "cutting": "landing a Strike",
        "near_escape": "the last two cards",
    },
}


SUMMARY: dict[Language, str] = {
    "en": "Across {matches} matches your accuracy is {accuracy}%. You are strongest {strong}; practise {focus}.",
}


NOT_ENOUGH: dict[Language, str] = {
    "en": "Finish a few more matches to unlock your insights.",
}


ROASTS: dict[Language, str] = {
    "en": "{name} is today's Donkey! {cards} cards picked up from {cuts} Strikes. Better luck next deal!",
}


def wrap(text: str, width: int = 34) -> list[str]:
    lines: list[str] = []
    for word in text.split():
        if lines and len(lines[-1]) + len(word) + 1 <= width:
            lines[-1] += " " + word
        else:
            lines.append(word)
    return lines[:6]


def card_svg(name: str, text: str) -> str:
    """A 1200x630 share card; every dynamic value is XML-escaped."""
    rows = "".join(
        f'<text x="600" y="{300 + 52 * index}" text-anchor="middle" '
        f'font-size="40" fill="#fff8e7">{escape(line)}</text>'
        for index, line in enumerate(wrap(text))
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" '
        'viewBox="0 0 1200 630">'
        '<rect width="1200" height="630" rx="36" fill="#1d3b2a"/>'
        '<rect x="24" y="24" width="1152" height="582" rx="28" fill="none" '
        'stroke="#e8b04b" stroke-width="6"/>'
        '<text x="600" y="120" text-anchor="middle" font-size="64" '
        'font-weight="700" fill="#e8b04b">KAZHUTHA</text>'
        f'<text x="600" y="210" text-anchor="middle" font-size="56" '
        f'fill="#ffffff">\U0001facf {escape(name)}</text>'
        f"{rows}</svg>"
    )
