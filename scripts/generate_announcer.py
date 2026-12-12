"""Render the table announcer's lines once, for the frontend to ship as files.

Gameplay call-outs must play instantly and cost nothing per match, so they are
rendered ahead of time instead of per move. The lines and the voice are
original: an energetic fantasy-arena announcer, not any series' cast.

    uv run python -m scripts.generate_announcer --out ../DonkE-Frontend/public/audio/announcer

Needs DONKE_GEMINI_API_KEY (and optionally DONKE_GEMINI_VOICE_MODEL). Existing
files are kept unless --force is given. Writes WAV; convert to Opus with
ffmpeg for a smaller download (see the frontend README).
"""

import argparse
import asyncio
from pathlib import Path

from app.core.config import Settings
from app.modules.ai.providers.gemini import Gemini

STYLE = (
    "An excited fantasy-arena announcer calling a card duel: bold, punchy, "
    "short, with a grin in the voice"
)
VOICE = "Puck"

# key -> line. Keys are the frontend's announcer cue names.
LINES: dict[str, str] = {
    "match-start": "Cards are dealt. Let the duel begin!",
    "your-turn": "Your turn!",
    "strike-1": "Strike!",
    "strike-2": "Strike! The pile changes hands!",
    "strike-3": "What a cut!",
    "pickup-you": "Ouch! You take the whole pile!",
    "last-card": "Last card! Someone is about to escape!",
    "escape-you": "You escaped! Brilliant!",
    "escape-other": "Another one breaks free!",
    "ten-seconds": "Ten seconds!",
    "win": "Free at last! You are out of the duel!",
    "donkey-you": "Hee-haw! You are the Donkey!",
    "donkey-other": "And the Donkey is decided!",
    "all-safe": "Everyone escapes! No Donkey today!",
    "rematch": "Again? Shuffle up!",
}


async def render(lines: dict[str, str]) -> dict[str, bytes]:
    provider = Gemini(Settings())
    rendered = {}
    try:
        for key, text in lines.items():
            audio = await provider.render(text, VOICE, STYLE)
            if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
                raise ValueError(f"{key}: the provider did not return WAV audio")
            rendered[key] = audio
    finally:
        await provider.close()
    return rendered


def main(out: Path, force: bool) -> None:
    out.mkdir(parents=True, exist_ok=True)
    missing = {
        key: text
        for key, text in LINES.items()
        if force or not (out / f"{key}.wav").exists()
    }
    for key, audio in asyncio.run(render(missing)).items():
        (out / f"{key}.wav").write_bytes(audio)
        print("wrote", key, len(audio), "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    main(args.out, args.force)
