"""Record every holding phrase a few times, to choose a take by ear.

Run: python -m scripts.record_fillers        (needs DEEPGRAM_API_KEY in .env; costs a little)

Deepgram says the same short phrase differently each time, so the voice page does not record
the phrases itself. This script writes several takes of each phrase to logs/filler_clips/
(not committed). Listen, then copy the take you like to bookly/voice_clips/ under the name
printed next to it. scripts/test_voice.py fails if a phrase has no saved recording.
"""
from pathlib import Path

from bookly import config, speech
from bookly.agent import HOLDING_PHRASES, LOOKUP_PHRASES

TAKES = 4
OUT = Path("logs/filler_clips")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for phrase in HOLDING_PHRASES + LOOKUP_PHRASES:
        for take in range(TAKES):
            pieces = speech.audio_chunks(phrase, speed=config.HOLDING_PHRASE_SPEEDS.get(phrase))
            if pieces is None:
                raise SystemExit("No audio came back. Is DEEPGRAM_API_KEY set in .env?")
            path = OUT / f"take{take}_{speech.clip_name(phrase)}"
            path.write_bytes(b"".join(pieces))
            print(f"{path}  ->  bookly/voice_clips/{speech.clip_name(phrase)}")


if __name__ == "__main__":
    main()
