"""Seasons that end in a finals: who may play it and how a match scores."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FinalsRules:
    title: str
    days: int = 5
    """The finals are the last this many days of the season."""
    online_points: int = 150
    min_matches: int = 5
    """Finals matches needed to be ranked."""
    max_seats: int = 4


FINALS: dict[str, FinalsRules] = {
    "black-clover-s1": FinalsRules(title="Wizard King, Season 1"),
}

# Scores are stored in sixths, so 2, 3 and 4 seat tables compare exactly.
SCORE_UNIT = 6


def match_score(players: int, place: int | None) -> int:
    """First place scores a full unit and last place nothing. A seat with no
    place (the Donkey, a forfeit, or still holding cards) scores nothing."""
    if place is None:
        return 0
    return (players - place) * SCORE_UNIT // (players - 1)
