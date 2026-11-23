"""Optional better voice: turn a reply's text into audio with Deepgram's speech API.

This is only the speaker. Deepgram is sent text the agent has already decided to say and
sends back an audio file of a voice reading it. It hears nothing and decides nothing:
listening stays with the browser, and every rule stays in bookly/agent.py.

It is optional. With no DEEPGRAM_API_KEY in .env, or if the call fails for any reason,
audio_chunks returns None and the voice page reads the reply with the browser's own voice.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from bookly import config

SPEAK_URL = "https://api.deepgram.com/v1/speak"
MAX_CHARACTERS = 2000  # Deepgram's stated limit for one request
PIECE_SIZE = 4096  # the most audio passed along at a time; less is sent if less has arrived

# The holding phrases are not recorded afresh each time: Deepgram says the same short phrase
# differently on every request (one take of "Alright... so," ran to seven seconds). So each
# phrase was recorded several times with scripts/record_fillers.py, one take was chosen by
# ear, and that take is kept here as a file.
CLIPS_FOLDER = Path(__file__).parent / "voice_clips"


def clip_name(phrase: str) -> str:
    """'Okay... so,' -> 'okay_so.mp3': the file a phrase's saved recording is kept in."""
    return "_".join(re.findall(r"[a-z]+", phrase.lower())) + ".mp3"


def saved_clip(phrase: str):
    """The saved recording of a holding phrase, or None if there is none."""
    path = CLIPS_FOLDER / clip_name(phrase)
    return path.read_bytes() if path.is_file() else None


def enabled() -> bool:
    return config.get_speech_key() is not None


def for_speech(text: str) -> str:
    """Wording for the ear: 'BK1042' is read as 'B K 1 0 4 2', not as a word and a number."""
    return re.sub(r"\b([A-Z]{2})(\d{3,})\b",
                  lambda m: " ".join(m.group(1)) + " " + " ".join(m.group(2)), text)


def audio_chunks(text: str, speed: float = None):
    """Return the MP3 audio of the text being read aloud, piece by piece, or None.

    The audio is handed on as Deepgram produces it, so the customer starts hearing the reply
    after the first piece arrives instead of after the whole recording is finished. None
    means no audio could be started (no key, or the call failed).

    speed is how fast the voice talks (1 is normal). Replies leave it alone; it is used only
    when recording the short holding phrases (scripts/record_fillers.py).
    """
    key = config.get_speech_key()
    text = for_speech(text).strip()[:MAX_CHARACTERS]
    if key is None or not text:
        return None
    settings = {"model": config.SPEECH_VOICE, "encoding": "mp3"}
    if speed is not None:
        settings["speed"] = speed
    query = urllib.parse.urlencode(settings)
    request = urllib.request.Request(
        f"{SPEAK_URL}?{query}",
        data=json.dumps({"text": text}).encode("utf-8"),
        headers={"Authorization": f"Token {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        response = urllib.request.urlopen(request, timeout=config.SPEECH_TIMEOUT_SECONDS)
        first = response.read1(PIECE_SIZE)
    except (urllib.error.URLError, TimeoutError, OSError):
        return None  # no audio; the page falls back to the browser's voice
    if not first:
        return None

    def pieces():
        try:
            piece = first
            while piece:
                yield piece
                piece = response.read1(PIECE_SIZE)
        except OSError:
            pass  # the connection dropped partway: the audio simply ends early
        finally:
            response.close()

    return pieces()
