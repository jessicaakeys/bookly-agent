"""Settings (model currently using) and API key for Anthropic API calls"""
import os
from pathlib import Path

from dotenv import load_dotenv

# The one place .env is loaded: the repo-root .env file, from any working directory.
# A variable already set in the real environment wins over .env.
load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MODEL = "claude-sonnet-5-5"  # the one model line; try claude-haiku-5-5 on the voice path later
MAX_TOKENS = 500  # cap on the length of one reply
MAX_STEPS_PER_TURN = 5  # most model calls code allows in one turn (an untested assumption)
VERIFICATION_FAILURE_LIMIT = 2  # failed verification attempts before code locks lookups


def get_api_key() -> str:
    """Read the key from the environment. It is never stored in the repo."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or key == "your-key-here":
        raise RuntimeError(
            "ANTHROPIC_API_KEY is missing. Copy .env.example to .env and put your key in it."
        )
    return key
