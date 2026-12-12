"""Check that every fixed story deal of a pack can be won.

A chapter plays one seeded deal on every attempt, so a deal that cannot be won
would block the chapter, and every chapter behind it, for all players. Each deal
is played many times by simulated players of mixed strength; the share of wins
is a rough difficulty, with 0 meaning no winning line was found.

    python -m scripts.check_story_seeds black-clover-s1
    python -m scripts.check_story_seeds black-clover-s1 --search asta_exam
"""

import argparse
import json
from dataclasses import replace
from random import Random
from uuid import UUID

from app.modules.game.dto.story_pin import StoryPin
from app.modules.game.helpers.seeded_duel import build_duel
from app.modules.story.dto.chapter import Chapter
from app.modules.story.helpers.chapters import CHAPTERS


def attempt(seed: int, pin: StoryPin, player: int) -> bool:
    """Play one duel as a simulated player and report whether it clears."""
    duel = build_duel(seed, pin)
    random = Random(seed * 1000 + player)  # noqa: S311
    iterations = random.choice((0, 40, 120))
    while duel.game.turn == 0:
        view = duel.player_view()
        card = None
        if len(view["legal_moves"]) > 1 and random.random() < 0.1:
            card = json.dumps(random.choice(view["legal_moves"]))
        if card is None:
            level = "hard" if iterations else "medium"
            card = duel.game.bot_move(
                0, level, iterations=iterations, seed=seed + player
            )
        assert card is not None
        # One call per duel, and it can only land if this player is able to cut.
        can_cut = len({held["suit"] for held in view["hand"]}) < 4
        call = can_cut and duel.available(view) and random.random() < 0.4
        duel, _ = duel.play(card, call)
    escaped = 0 in duel.player_view()["escape_order"]
    return escaped and duel.objective().met


def win_rate(chapter: Chapter, players: int, seed: int | None = None) -> float:
    pin = StoryPin(UUID(int=0), "check", "asta", None, route=chapter.route)
    deal = chapter.seed if seed is None else seed
    return sum(attempt(deal, pin, player) for player in range(players)) / players


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", choices=tuple(CHAPTERS))
    parser.add_argument("--players", type=int, default=40)
    parser.add_argument("--search", help="Try other seeds for one chapter id")
    args = parser.parse_args()
    chapters = CHAPTERS[args.pack]
    if args.search:
        chapter = next(entry for entry in chapters if entry.id == args.search)
        for seed in range(chapter.seed, chapter.seed + 30):
            rate = win_rate(replace(chapter, seed=seed), args.players)
            print(f"{seed}\t{rate:.0%}")
        return
    for chapter in chapters:
        print(
            f"{chapter.act}\t{chapter.id:<22}{chapter.route}\t{chapter.seed}\t"
            f"{win_rate(chapter, args.players):.0%}",
            flush=True,
        )


if __name__ == "__main__":
    main()
