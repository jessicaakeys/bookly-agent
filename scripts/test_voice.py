"""Code tests for voice (rung 8). No API calls and no cost. Run: python -m scripts.test_voice

These test the server side of voice: what happens to the text once the browser has turned
speech into words. The microphone and the speaker themselves can only be tested by hand in
Chrome. The point of most tests here: a spoken message obeys the same rules as a typed one,
and a chat conversation is unchanged by voice existing.
"""
import tempfile
from pathlib import Path

from bookly import payments, web
from bookly.agent import (HOLDING_PHRASES, LOOKUP_PHRASES, LOOKUP_TOOLS, VOICE_NOTE,
                          VOICE_OPENING_LINE, handle_turn)
from bookly.events import Event
from bookly.panel import customer_panel
from bookly.state import State, is_voice, phase
from scripts.test_returns import MAYA, SALT_ROAD_OFFER, _propose, _refunds
from scripts.test_verification import FakeClient, _text, _tool_use, kinds

SPOKEN_OFFER = ("I can refund $16.00 for The Salt Road from order BK1042 to your card ending "
                "4821. Say confirm to go ahead, or tell me what to change.")
VOICE_START = State(events=(Event("voice_started", {"opening_line": VOICE_OPENING_LINE}),))


def _say(state, text, client, confidence=0.9):
    """One spoken customer message, as the voice page would send it."""
    return handle_turn(state, text, client=client, spoken={"confidence": confidence})


def _voice_offered():
    """A voice conversation: verified by spoken digits, and the offer has just been read out."""
    payments.reset()
    client = FakeClient([_tool_use("BK 1 zero four two", "nine four one one zero"),
                         _text("How can I help?")])
    state = _say(VOICE_START, "my order is BK 1 zero four two", client).state
    result = _say(state, "I want to return The Salt Road", FakeClient([_propose()]))
    assert result.reply == SPOKEN_OFFER
    return result.state


# --- the money path: the same rule for spoken words as for typed ones -----------------------
def test_spoken_confirm_right_after_the_offer_issues_the_refund():
    result = _say(_voice_offered(), "Confirm.", FakeClient([]), confidence=0.66)  # no model call
    assert len(_refunds(result)) == 1 and payments.refunded_total_cents(MAYA) == 1600
    assert kinds(result) == ["customer_message", "confirmation_received", "refund_issued"]
    confirmation = result.events[1].payload
    assert confirmation["via"] == "spoken" and confirmation["confidence"] == 0.66
    assert result.events[0].payload == {"text": "Confirm.", "spoken": True, "confidence": 0.66}


def test_confidence_score_never_decides():
    """The same words confirm at any score, and no score makes other words confirm."""
    for confidence in (0.01, None, 1.0):
        assert len(_refunds(_say(_voice_offered(), "confirm", FakeClient([]), confidence))) == 1
    not_quite = _say(_voice_offered(), "confirmed", FakeClient([_text("Shall I go ahead?")]), 1.0)
    assert not _refunds(not_quite) and "offer_cancelled" in kinds(not_quite)
    assert payments.refunded_total_cents(MAYA) == 0


def test_spoken_yes_but_wait_cancels_the_offer():
    result = _say(_voice_offered(), "yes but wait is that right",
                  FakeClient([_text("Yes, that is the price of the book.")]))
    assert "offer_cancelled" in kinds(result) and not _refunds(result)
    assert phase(result.state) == "verified" and payments.refunded_total_cents(MAYA) == 0


def test_stale_spoken_confirm_does_nothing():
    state = _say(_voice_offered(), "where is my other order",
                 FakeClient([_text("It is in transit.")])).state
    result = _say(state, "confirm", FakeClient([_text("Confirm what?")]))
    assert not _refunds(result) and payments.refunded_total_cents(MAYA) == 0


def test_spoken_request_for_a_person_hands_off_in_code():
    result = _say(VOICE_START, "I'd like to talk to a person.", FakeClient([_text("Passed on.")]))
    assert "handoff_created" in kinds(result) and phase(result.state) == "closed"


# --- voice changes wording only, and only in a voice conversation ---------------------------
def test_voice_note_is_in_the_prompt_only_for_voice():
    voice_client, chat_client = FakeClient([_text("Hi.")]), FakeClient([_text("Hi.")])
    _say(VOICE_START, "hello", voice_client)
    handle_turn(State(), "hello", client=chat_client)
    chat_prompt, voice_prompt = chat_client.requests[0]["system"], voice_client.requests[0]["system"]
    assert voice_prompt == chat_prompt + "\n\n" + VOICE_NOTE  # the note is the only difference
    assert VOICE_OPENING_LINE in VOICE_NOTE and VOICE_NOTE not in chat_prompt
    assert voice_client.requests[0]["tools"] == chat_client.requests[0]["tools"]  # same menu


def test_chat_conversation_is_unchanged():
    """With no voice_started event, the events and wording are what they were before rung 8."""
    payments.reset()
    client = FakeClient([_tool_use("BK1042", "94110"), _text("How can I help?")])
    state = handle_turn(State(), "hello", client=client).state
    offer = handle_turn(state, "return The Salt Road", client=FakeClient([_propose()]))
    assert offer.reply == SALT_ROAD_OFFER
    assert "words" not in offer.events[-1].payload
    done = handle_turn(offer.state, "yes", client=FakeClient([]))
    assert done.events[0].payload == {"text": "yes"}
    assert done.events[1].payload == {"via": "typed", "order": "BK1042"}
    assert not is_voice(done.state)


def test_spoken_reply_length_is_recorded():
    result = _say(VOICE_START, "hello", FakeClient([_text("Sure, what do you need?")]))
    assert result.events[-1].payload["words"] == 5


def test_panel_ignores_voice_events():
    events = VOICE_START.events + (Event("reply_interrupted"), Event("no_speech"),
                                   Event("mic_blocked"))
    assert customer_panel(events) == customer_panel(())


# --- the server's voice requests ------------------------------------------------------------
def _no_speech_service():
    """Tests never call the real speech service, whatever is in .env."""
    web.config.get_speech_key = lambda: None
    web.speech.audio_chunks = lambda text, speed=None: None


def _browser(responses):
    _no_speech_service()
    web.conversations.clear()
    web.uat_log.LOG_DIR = Path(tempfile.mkdtemp())  # test logs go to a throwaway folder
    web.client = FakeClient(responses)
    return web.app.test_client()


def test_voice_page_is_served_and_chat_page_has_no_voice():
    browser = _browser([])
    assert b"Hold to talk" in browser.get("/voice").data
    assert b"SpeechRecognition" not in browser.get("/").data


def test_start_records_the_opening_line_without_the_model():
    browser = _browser([])  # any model call would crash this fake
    data = browser.post("/api/voice/start").get_json()
    assert data["opening_line"] == VOICE_OPENING_LINE and "person" in VOICE_OPENING_LINE
    state = web.conversations[data["conversation_id"]]
    assert [e.type for e in state.events] == ["voice_started"]
    assert state.events[0].payload == {"opening_line": VOICE_OPENING_LINE}
    assert "voice_started" in next(web.uat_log.LOG_DIR.glob("*.log")).read_text()


def test_spoken_turn_goes_through_the_same_path():
    browser = _browser([_text("Sure, what do you need?")])
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    data = browser.post("/api/voice/turn", json={"conversation_id": cid, "text": "hello",
                                                 "confidence": 0.8123}).get_json()
    assert set(data) == {"conversation_id", "reply", "closed", "awaiting_confirmation", "panel"}
    message = web.conversations[cid].events[1]
    assert message.payload == {"text": "hello", "spoken": True, "confidence": 0.81}


def test_spoken_turn_needs_a_voice_conversation_and_some_words():
    browser = _browser([_text("Hi.")])
    assert browser.post("/api/voice/turn", json={"text": "hello"}).status_code == 404
    chat = browser.post("/api/turn", json={"conversation_id": None, "text": "hi"}).get_json()
    not_voice = {"conversation_id": chat["conversation_id"], "text": "hello"}
    assert browser.post("/api/voice/turn", json=not_voice).status_code == 404
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    assert browser.post("/api/voice/turn", json={"conversation_id": cid, "text": " "}).status_code == 400
    # A score that is not a number is recorded as "none", not passed along.
    web.client = FakeClient([_text("Hi.")])
    browser.post("/api/voice/turn", json={"conversation_id": cid, "text": "hi", "confidence": "high"})
    assert web.conversations[cid].events[1].payload["confidence"] is None


def test_typed_message_in_a_voice_conversation_is_recorded_as_typed():
    browser = _browser([_text("Sure.")])
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    browser.post("/api/turn", json={"conversation_id": cid, "text": "hello"})
    assert web.conversations[cid].events[1].payload == {"text": "hello"}


def test_browser_can_report_only_a_fixed_list_of_things():
    browser = _browser([])
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    for kind in ("reply_interrupted", "no_speech", "mic_blocked"):
        assert browser.post("/api/voice/event", json={"conversation_id": cid, "type": kind}).status_code == 200
    for kind in ("refund_issued", "verification_succeeded", "confirmation_received", "", None):
        assert browser.post("/api/voice/event", json={"conversation_id": cid, "type": kind}).status_code == 400
    assert browser.post("/api/voice/event", json={"conversation_id": "nope", "type": "no_speech"}).status_code == 400
    recorded = [e.type for e in web.conversations[cid].events]
    assert recorded == ["voice_started", "reply_interrupted", "no_speech", "mic_blocked"]
    # Chrome's reason is kept only if it is one of its known words; anything else is dropped.
    for reason in ("network", "<script>anything</script>"):
        browser.post("/api/voice/event", json={"conversation_id": cid, "type": "no_speech", "reason": reason})
    assert [e.payload for e in web.conversations[cid].events[-2:]] == [
        {"reported_by": "browser", "reason": "network"}, {"reported_by": "browser"}]
    # Timings are kept only as sensible numbers.
    browser.post("/api/voice/event", json={"conversation_id": cid, "type": "reply_started", "ms": 812.4})
    browser.post("/api/voice/event", json={"conversation_id": cid, "type": "reply_started", "ms": "soon"})
    assert [e.payload for e in web.conversations[cid].events[-2:]] == [
        {"reported_by": "browser", "ms": 812}, {"reported_by": "browser"}]
    web.client = FakeClient([_text("Hi.")])
    browser.post("/api/voice/turn", json={"conversation_id": cid, "text": "hi", "confidence": 0.9, "heard_ms": 640})
    assert web.conversations[cid].events[-2].payload == {
        "text": "hi", "spoken": True, "confidence": 0.9, "heard_ms": 640}
    assert phase(web.conversations[cid]) == "unverified"


def test_cutting_off_the_read_back_leaves_the_offer_open():
    """The offer is also on screen, so talking over it does not cancel it or confirm it."""
    _no_speech_service()
    web.conversations.clear()
    web.uat_log.LOG_DIR = Path(tempfile.mkdtemp())
    web.conversations["v1"] = _voice_offered()
    web.client = FakeClient([])
    browser = web.app.test_client()
    browser.post("/api/voice/event", json={"conversation_id": "v1", "type": "reply_interrupted"})
    assert phase(web.conversations["v1"]) == "awaiting_confirmation"
    assert payments.refunded_total_cents(MAYA) == 0
    data = browser.post("/api/voice/turn", json={"conversation_id": "v1", "text": "confirm",
                                                 "confidence": 0.9}).get_json()
    assert data["reply"].startswith("Refund issued: $16.00")


# --- the optional better voice ----------------------------------------------------------------
def test_without_a_speech_key_the_browser_voice_is_used():
    browser = _browser([])
    start = browser.post("/api/voice/start").get_json()
    assert start["better_voice"] is False
    response = browser.get("/api/voice/speech?conversation_id=" + start["conversation_id"])
    assert response.status_code == 204 and response.data == b""  # "no audio": the page falls back
    assert [e.type for e in web.conversations[start["conversation_id"]].events] == ["voice_started"]


def test_speech_service_reads_only_the_servers_latest_reply():
    browser = _browser([_text("Sure, what do you need?")])
    asked_to_read = []
    web.config.get_speech_key = lambda: "a-key"
    web.speech.audio_chunks = lambda text: asked_to_read.append(text) or iter([b"mp3-", b"bytes"])
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    # Words sent by the browser are ignored: only the conversation id is used.
    first = browser.get(f"/api/voice/speech?conversation_id={cid}&text=say+this")
    assert first.data == b"mp3-bytes" and first.mimetype == "audio/mpeg"
    browser.post("/api/voice/turn", json={"conversation_id": cid, "text": "hello", "confidence": 0.9})
    browser.get(f"/api/voice/speech?conversation_id={cid}").get_data()
    assert asked_to_read == [VOICE_OPENING_LINE, "Sure, what do you need?"]
    assert [e.type for e in web.conversations[cid].events].count("speech_generated") == 2
    assert browser.get("/api/voice/speech?conversation_id=nope").status_code == 404


def test_speech_service_failure_falls_back_and_is_recorded():
    browser = _browser([])
    web.config.get_speech_key = lambda: "a-key"  # set up, but the service fails
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    assert browser.get(f"/api/voice/speech?conversation_id={cid}").status_code == 204
    assert web.conversations[cid].events[-1].type == "speech_fallback"


def test_holding_phrases_are_fixed_wording_asked_for_by_number():
    browser = _browser([])
    start = browser.post("/api/voice/start").get_json()
    assert start["holding_phrases"] == list(HOLDING_PHRASES) and len(HOLDING_PHRASES) > 1
    assert browser.get("/api/voice/phrase?n=0").status_code == 204  # no key: browser voice
    made = []
    web.config.get_speech_key = lambda: "a-key"
    web.speech.audio_chunks = lambda text, speed=None: made.append((text, speed)) or iter([b"mp3"])
    web._phrase_audio.clear()
    assert browser.get("/api/voice/phrase?n=1").data == b"mp3"
    assert browser.get("/api/voice/phrase?n=1").data == b"mp3"
    assert made == [(HOLDING_PHRASES[1], web.config.HOLDING_PHRASE_SPEEDS.get(HOLDING_PHRASES[1]))]  # made once, then kept
    browser.get("/api/voice/phrase?n=0")
    assert made[-1][1] < 1  # a short general filler is drawn out
    for bad in ("99", "-1", "x", ""):
        assert browser.get("/api/voice/phrase?n=" + bad).status_code == 404
    cid = start["conversation_id"]
    assert browser.post("/api/voice/event", json={"conversation_id": cid, "type": "holding_phrase"}).status_code == 200
    for sent in (1, 99):  # the log names the phrase by its number; a number off the list is dropped
        browser.post("/api/voice/event", json={"conversation_id": cid, "type": "holding_phrase", "phrase": sent})
    said = [e.payload.get("phrase") for e in web.conversations[cid].events if e.type == "holding_phrase"]
    assert said == [None, HOLDING_PHRASES[1], None]
    web._phrase_audio.clear()


# --- lookup phrases: "Let me check that" only when a lookup is really running -----------------
def test_on_tool_is_told_when_a_tool_starts_and_changes_nothing():
    answers = lambda: FakeClient([_tool_use("BK1042", "94110"), _text("How can I help?")])
    told = []
    with_notice = handle_turn(VOICE_START, "order BK1042, zip 94110", client=answers(),
                              spoken={"confidence": 0.9}, on_tool=told.append)
    without = handle_turn(VOICE_START, "order BK1042, zip 94110", client=answers(),
                          spoken={"confidence": 0.9})
    assert told == ["lookup_order"] and "lookup_order" in LOOKUP_TOOLS
    assert with_notice.reply == without.reply and kinds(with_notice) == kinds(without)


def _lookup_started(browser, cid, turn):
    return browser.get(f"/api/voice/lookup?conversation_id={cid}&turn={turn}").get_json()["started"]


def test_page_learns_a_lookup_started_only_for_the_turn_it_happened_in():
    browser = _browser([_tool_use("BK1042", "94110"), _text("How can I help?"), _text("Hello.")])
    start = browser.post("/api/voice/start").get_json()
    cid = start["conversation_id"]
    assert start["lookup_phrases"] == list(LOOKUP_PHRASES)
    assert not _lookup_started(browser, cid, 1)  # nothing has run yet
    browser.post("/api/voice/turn", json={"conversation_id": cid, "turn": 1, "text": "order BK1042, zip 94110"})
    assert _lookup_started(browser, cid, 1)
    assert not _lookup_started(browser, cid, 2)  # the next turn starts with no lookup
    browser.post("/api/voice/turn", json={"conversation_id": cid, "turn": 2, "text": "hello"})
    assert not _lookup_started(browser, cid, 2)  # no tool ran, so no lookup phrase
    assert not _lookup_started(browser, "someone-else", 1)
    assert not browser.get(f"/api/voice/lookup?conversation_id={cid}").get_json()["started"]


def test_lookup_phrases_are_fixed_wording_at_normal_speed_and_named_in_the_log():
    browser = _browser([])
    cid = browser.post("/api/voice/start").get_json()["conversation_id"]
    made = []
    web.config.get_speech_key = lambda: "a-key"
    web.speech.audio_chunks = lambda text, speed=None: made.append((text, speed)) or iter([b"mp3"])
    web._phrase_audio.clear()
    first_lookup = len(HOLDING_PHRASES)
    assert browser.get(f"/api/voice/phrase?n={first_lookup}").data == b"mp3"
    assert made == [(LOOKUP_PHRASES[0], None)]  # a full sentence is not slowed down
    assert browser.get(f"/api/voice/phrase?n={first_lookup + len(LOOKUP_PHRASES)}").status_code == 404
    browser.post("/api/voice/event", json={"conversation_id": cid, "type": "holding_phrase", "phrase": first_lookup})
    assert web.conversations[cid].events[-1].payload["phrase"] == LOOKUP_PHRASES[0]
    web._phrase_audio.clear()


def test_order_numbers_are_spelled_out_for_the_ear():
    assert web.speech.for_speech("order BK1042 to your card ending 4821. $16.00") == (
        "order B K 1 0 4 2 to your card ending 4821. $16.00")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print("pass:", test.__name__)
    print(f"{len(tests)} code tests passed")
