"""Web wrapper: a small server for the chat page. Run: python -m bookly.web

Then open http://127.0.0.1:8000 in a browser. The server answers four kinds of request:
  GET  /            send the chat page
  POST /api/turn    take one typed customer message, call handle_turn, send back the reply
  POST /api/person  the "Talk to a person" button; same path, with no typed message
  POST /api/confirm the "Confirm" button under a refund offer; same path again

Voice (rung 8) adds a second page and three requests, all in one block near the end:
  GET  /voice            send the voice page
  POST /api/voice/start  begin a voice conversation; code supplies the fixed opening line
  POST /api/voice/turn   one spoken customer message (already turned into text by the browser)
  POST /api/voice/event  the browser reports something only it can know (speech cut off,
                         nothing heard, microphone refused)
  GET  /api/voice/phrase audio of one fixed holding phrase ("Okay, so,"), by number
  GET  /api/voice/lookup whether a lookup has started in the spoken turn still running
  GET  /api/voice/speech audio of the agent's latest reply in a better voice, if a Deepgram
                         key is set (see bookly/speech.py); otherwise the browser's voice is used

Each conversation's state is kept here on the server, in memory. The browser holds only a
random conversation id. "Verified" is worked out from the recorded events, so the events
must never be somewhere a customer could edit them. Restarting the server forgets every
conversation. Every event is also written to a file in logs/ (see
bookly/uat_log.py), which does survive a restart.
"""
import secrets
import threading
import time

from flask import Flask, Response, jsonify, request

from bookly import config, speech, uat_log
from bookly.agent import (HOLDING_PHRASES, LOOKUP_PHRASES, LOOKUP_TOOLS, VOICE_OPENING_LINE,
                          handle_turn)
from bookly.events import Event
from bookly.panel import customer_panel
from bookly.state import State, is_voice, phase

HOST = "127.0.0.1"  # this machine only; nothing else on the network can reach it
PORT = 8000

app = Flask(__name__)  # serves files in bookly/static/ under /static/
conversations = {}  # conversation id -> State
one_turn_at_a_time = threading.Lock()  # a double click must not run two turns on one state
client = None  # None means handle_turn makes the real API client; tests put a fake here


@app.get("/")
def page():
    return app.send_static_file("index.html")


@app.post("/api/turn")
def turn():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    if not text:
        return jsonify(error="Please type a message."), 400
    return _run_turn(data.get("conversation_id"), text, button=None)


@app.post("/api/person")
def person():
    data = request.get_json(silent=True) or {}
    return _run_turn(data.get("conversation_id"), "", button="person")


@app.post("/api/confirm")
def confirm():
    data = request.get_json(silent=True) or {}
    return _run_turn(data.get("conversation_id"), "", button="confirm")


def _run_turn(conversation_id, text, button, spoken=None, on_tool=None):
    with one_turn_at_a_time:
        if conversation_id is None:
            # The first message of a conversation: the server makes up the id.
            conversation_id = secrets.token_urlsafe(16)
            conversations[conversation_id] = State()
        elif conversation_id not in conversations:
            # An id the server does not know, for example after a restart.
            return jsonify(error="This conversation has expired. Please start a new one."), 404

        result = handle_turn(conversations[conversation_id], text, client=client, button=button,
                             spoken=spoken, on_tool=on_tool)
        conversations[conversation_id] = result.state

        # The full record goes to the test log, never to the customer's page.
        uat_log.write(conversation_id, result.events)

        # The customer's page gets the reply, whether the chat is closed, whether to show the
        # Confirm button, and the panel: lines worded by code from an allow-list of events.
        # Never the raw events and never the ticket.
        return jsonify(
            conversation_id=conversation_id,
            reply=result.reply,
            closed=phase(result.state) == "closed",
            awaiting_confirmation=phase(result.state) == "awaiting_confirmation",
            panel=customer_panel(result.state.events),
        )


# --- Voice (rung 8) --------------------------------------------------------------------------
# The browser does the listening and the speaking. What reaches the server is text, and it
# goes through the same _run_turn and handle_turn as a typed message.

# The only things the browser may report about itself. No rule depends on any of them.
# reply_started is timing only: how long the customer waited to hear a reply begin.
# holding_phrase means the page filled a long wait with one of the fixed holding phrases.
BROWSER_EVENTS = {"reply_interrupted", "no_speech", "mic_blocked", "reply_started",
                  "holding_phrase"}
# Chrome's own fixed words for why listening failed. Recorded only if it is one of these.
LISTEN_ERRORS = {"no-speech", "aborted", "audio-capture", "network", "not-allowed",
                 "service-not-allowed", "language-not-supported"}


@app.get("/voice")
def voice_page():
    return app.send_static_file("voice.html")


@app.post("/api/voice/start")
def voice_start():
    """Begin a voice conversation. Code, not the model, supplies the opening line."""
    with one_turn_at_a_time:
        conversation_id = secrets.token_urlsafe(16)
        started = Event("voice_started", {"opening_line": VOICE_OPENING_LINE})
        conversations[conversation_id] = State(events=(started,))
        uat_log.write(conversation_id, [started])
    return jsonify(conversation_id=conversation_id, opening_line=VOICE_OPENING_LINE,
                   better_voice=speech.enabled(), holding_phrases=list(HOLDING_PHRASES),
                   lookup_phrases=list(LOOKUP_PHRASES))


def _whole_number(value):
    """A timing sent by the browser, kept only if it is a sensible number of milliseconds."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < 600000:
        return None
    return round(value)


def _voice_conversation(data):
    """The id of a known voice conversation, or None."""
    conversation_id = data.get("conversation_id")
    state = conversations.get(conversation_id) if isinstance(conversation_id, str) else None
    return conversation_id if state is not None and is_voice(state) else None


@app.post("/api/voice/turn")
def voice_turn():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    conversation_id = _voice_conversation(data)
    if conversation_id is None:
        return jsonify(error="This conversation has expired. Please start a new one."), 404
    if not text:
        return jsonify(error="I didn't catch that."), 400
    confidence = data.get("confidence")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
        confidence = None  # only a number is recorded
    spoken = {"confidence": None if confidence is None else round(confidence, 2)}
    if (heard_ms := _whole_number(data.get("heard_ms"))) is not None:
        spoken["heard_ms"] = heard_ms  # timing only: Chrome's wait before handing over the words
    # The page numbers its spoken turns. When a lookup tool starts, that number is noted so
    # the page can find out, while it is still waiting, that a lookup is really running.
    turn = _whole_number(data.get("turn"))

    def note_lookup(tool_name):
        if tool_name in LOOKUP_TOOLS and turn is not None:
            lookup_started[conversation_id] = turn

    return _run_turn(conversation_id, text, button=None, spoken=spoken, on_tool=note_lookup)


lookup_started = {}  # conversation id -> the number of the spoken turn in which a lookup began


@app.get("/api/voice/lookup")
def voice_lookup():
    """Has a lookup started in this spoken turn? The page asks while it waits for the reply.

    It answers from a note made when the tool was started, so "Let me check that" is said
    only when a lookup is really running. It does not wait for the turn to finish.
    """
    turn = request.args.get("turn", type=int)
    started = turn is not None and lookup_started.get(request.args.get("conversation_id")) == turn
    return jsonify(started=started)


@app.post("/api/voice/event")
def voice_event():
    data = request.get_json(silent=True) or {}
    kind = data.get("type")
    with one_turn_at_a_time:
        conversation_id = _voice_conversation(data)
        if conversation_id is None or kind not in BROWSER_EVENTS:
            return jsonify(error="Not recorded."), 400
        reason = data.get("reason")
        details = {"reason": reason} if isinstance(reason, str) and reason in LISTEN_ERRORS else {}
        if (ms := _whole_number(data.get("ms"))) is not None:
            details["ms"] = ms
        # Which holding phrase was said: the page sends its number, the log gets the wording.
        number = _whole_number(data.get("phrase"))
        if kind == "holding_phrase" and number is not None and number < len(ALL_PHRASES):
            details["phrase"] = ALL_PHRASES[number]
        _record(conversation_id, Event(kind, {"reported_by": "browser", **details}))
    return jsonify(ok=True)


def _record(conversation_id, event):
    """Add one event to a conversation's record and its log file. Call with the lock held."""
    state = conversations[conversation_id]
    conversations[conversation_id] = State(messages=state.messages, events=state.events + (event,))
    uat_log.write(conversation_id, [event])


def _latest_reply(state) -> str:
    """The words most recently said to the customer: the last reply, or the opening line."""
    for message in reversed(state.messages):
        if message["role"] == "assistant":
            content = message["content"]
            if isinstance(content, str):
                return content
            return "".join(block["text"] for block in content if block["type"] == "text")
    return VOICE_OPENING_LINE


@app.get("/api/voice/speech")
def voice_speech():
    """Audio of the agent's latest reply, read by the better voice.

    The browser sends only the conversation id, never the words. The server speaks what it
    has on record as the latest reply, so this cannot be used to make the paid voice say
    something else. No audio (no key, or the speech service failed) is answered with "no
    content", and the page reads the reply with the browser's own voice. The audio is
    passed to the browser piece by piece as it is made, so playing starts early.
    """
    with one_turn_at_a_time:
        conversation_id = _voice_conversation({"conversation_id": request.args.get("conversation_id")})
        if conversation_id is None:
            return jsonify(error="This conversation has expired. Please start a new one."), 404
        text = _latest_reply(conversations[conversation_id])
    if not speech.enabled():
        return "", 204
    started = time.time()
    audio = speech.audio_chunks(text)  # a network call, so it runs without holding the lock
    ms = round((time.time() - started) * 1000)  # the wait until the first piece of audio
    with one_turn_at_a_time:
        if audio is None:
            _record(conversation_id, Event("speech_fallback", {"to": "browser voice", "ms": ms}))
        else:
            _record(conversation_id, Event("speech_generated", {
                "voice": config.SPEECH_VOICE, "first_audio_ms": ms, "characters": len(text)}))
    if audio is None:
        return "", 204
    return Response(audio, mimetype="audio/mpeg")


# The page asks for a phrase by its number in this one list: the general fillers first, then
# the lookup phrases.
ALL_PHRASES = HOLDING_PHRASES + LOOKUP_PHRASES
_phrase_audio = {}  # phrase number -> its audio, made once and kept


@app.get("/api/voice/phrase")
def voice_phrase():
    """Audio of one fixed holding phrase in the better voice, for the page to keep ready.

    The browser asks by number, so only the phrases worded in bookly/agent.py can be spoken.
    """
    number = request.args.get("n", type=int)
    if number is None or not 0 <= number < len(ALL_PHRASES):
        return jsonify(error="No such phrase."), 404
    if number not in _phrase_audio:
        pieces = None
        if speech.enabled():
            phrase = ALL_PHRASES[number]
            pieces = speech.audio_chunks(phrase, speed=config.HOLDING_PHRASE_SPEEDS.get(phrase))
        if pieces is None:
            return "", 204  # no better voice: the page uses the browser's voice
        _phrase_audio[number] = b"".join(pieces)
    return Response(_phrase_audio[number], mimetype="audio/mpeg")


def main() -> None:
    config.get_api_key()  # stop now, with a clear message, if the key is missing
    print(f"Bookly web chat: open http://{HOST}:{PORT} (Ctrl+C to stop)")
    print(f"Voice (desktop Chrome): http://{HOST}:{PORT}/voice")
    print(f"Each conversation is logged to a file in {uat_log.LOG_DIR}/")
    app.run(host=HOST, port=PORT)


if __name__ == "__main__":
    main()
