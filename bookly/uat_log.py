"""The test log: every recorded event of every web conversation, written to a text file.

One file per conversation in the logs/ folder, one line per event: the time, the event type,
and the event's details. Unlike the customer panel this hides nothing: it is the full record
(tool calls, refusals, timings, the handoff ticket), for checking what happened during
hands-on testing. The folder is not committed: it holds whatever was typed into the chat.
"""
import json
import time
from pathlib import Path

LOG_DIR = Path("logs")  # relative to where the server is started (the repo root)
_files = {}  # conversation id -> that conversation's log file


def write(conversation_id: str, events) -> None:
    """Add these events to the conversation's log file, creating it on the first turn."""
    if conversation_id not in _files:
        LOG_DIR.mkdir(exist_ok=True)
        started = time.strftime("%Y-%m-%d_%H%M%S")
        _files[conversation_id] = LOG_DIR / f"{started}_{conversation_id[:6]}.log"
    with open(_files[conversation_id], "a", encoding="utf-8") as log:
        for event in events:
            clock = time.strftime("%H:%M:%S", time.localtime(event.timestamp))
            log.write(f"{clock}  {event.type:<27} {json.dumps(event.payload)}\n")
