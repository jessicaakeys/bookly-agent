"""Code tests for the web wrapper and the "Talk to a person" button. No API calls and no cost.

Run: python -m scripts.test_web
Uses Flask's built-in test browser (no real server is started) and the same fake model as
scripts/test_verification.py.
"""
import tempfile
from pathlib import Path

import anthropic

from bookly import web
from bookly.agent import CLOSED_REPLY, ERROR_REPLY, HANDOFF_FALLBACK_REPLY, handle_turn
from bookly.state import State, phase
from scripts.test_verification import FakeClient, _text, _tool_use, kinds


class DownClient(FakeClient):
    """A fake model that cannot be reached: every call fails like a network outage."""

    def _create(self, **request):
        self.requests.append(request)
        raise anthropic.APIConnectionError(request=None)  # the error the real SDK raises


def _browser(responses):
    """A fresh pretend browser, with the fake model answering in place of the API."""
    web.conversations.clear()
    web.uat_log.LOG_DIR = Path(tempfile.mkdtemp())  # test logs go to a throwaway folder
    web.client = FakeClient(responses)
    return web.app.test_client()


def test_page_is_served():
    response = _browser([]).get("/")
    assert response.status_code == 200 and b"Talk to a person" in response.data


def test_typed_turn_returns_only_reply_and_closed():
    browser = _browser([_text("Hi! How can I help?")])
    data = browser.post("/api/turn", json={"conversation_id": None, "text": "hello"}).get_json()
    assert data["reply"] == "Hi! How can I help?" and data["closed"] is False
    # The page gets these five things and nothing else: no raw events, no ticket.
    assert set(data) == {"conversation_id", "reply", "closed", "awaiting_confirmation", "panel"}
    assert data["panel"] == {"account": {"found": False, "order": None}, "steps": [], "handoff": None}


def test_every_event_is_written_to_the_log_file():
    browser = _browser([_text("Hi! How can I help?")])
    browser.post("/api/turn", json={"conversation_id": None, "text": "hello"})
    files = list(web.uat_log.LOG_DIR.glob("*.log"))
    assert len(files) == 1
    lines = files[0].read_text().splitlines()
    assert [line.split()[1] for line in lines] == ["customer_message", "model_reply"]
    assert '"text": "hello"' in lines[0]


def test_button_hands_off_without_asking_the_model():
    result = handle_turn(State(), "", client=FakeClient([_text("Passed to a person.")]),
                         button="person")
    created = [e for e in result.events if e.type == "handoff_created"]
    assert len(created) == 1 and created[0].payload["trigger"] == "customer_asked"
    assert "person_button_pressed" in kinds(result)
    assert "customer_message" not in kinds(result)  # a press is not words the customer said
    assert created[0].payload["ticket"]["customer_said"] == []
    assert phase(result.state) == "closed"


def test_button_keeps_what_was_verified_in_the_ticket():
    client = FakeClient([_tool_use("BK1042", "94110"), _text("Delivered.")])
    state = handle_turn(State(), "where is BK1042, zip 94110", client=client).state
    result = handle_turn(state, "", client=FakeClient([_text("Passed to a person.")]),
                         button="person")
    ticket = [e for e in result.events if e.type == "handoff_created"][0].payload["ticket"]
    assert ticket["verified"] is True and ticket["verified_with_order"] == "BK1042"
    assert ticket["customer_said"] == ["where is BK1042, zip 94110"]


def test_button_through_the_server_closes_the_chat():
    browser = _browser([_text("Passed to a person.")])
    data = browser.post("/api/person", json={"conversation_id": None}).get_json()
    assert data["closed"] is True
    # A message after closing gets the fixed line. The fake model has no responses left,
    # so any model call here would crash the test.
    later = browser.post("/api/turn", json={"conversation_id": data["conversation_id"],
                                            "text": "my order is BK1042, zip 94110"}).get_json()
    assert later["reply"] == CLOSED_REPLY and later["closed"] is True


def test_two_conversations_do_not_share_state():
    browser = _browser([_tool_use("BK1042", "94110"), _text("Delivered."), _text("Hi!")])
    first = browser.post("/api/turn", json={"conversation_id": None,
                                            "text": "BK1042, zip 94110"}).get_json()
    second = browser.post("/api/turn", json={"conversation_id": None, "text": "hello"}).get_json()
    assert first["conversation_id"] != second["conversation_id"]
    assert phase(web.conversations[first["conversation_id"]]) == "verified"
    assert phase(web.conversations[second["conversation_id"]]) == "unverified"


def test_bad_requests_are_refused():
    browser = _browser([])
    assert browser.post("/api/turn", json={"conversation_id": None, "text": "  "}).status_code == 400
    assert browser.post("/api/turn", json={"conversation_id": "made-up", "text": "hi"}).status_code == 404
    assert browser.post("/api/person", json={"conversation_id": "made-up"}).status_code == 404
    assert web.conversations == {} and web.client.requests == []  # nothing created, no model call


def test_model_outage_gets_a_fixed_reply():
    result = handle_turn(State(), "hello", client=DownClient([]))
    assert result.reply == ERROR_REPLY and "model_error" in kinds(result)
    assert phase(result.state) == "unverified"
    assert result.state.messages[-1]["role"] == "assistant"  # the saved conversation stays valid


def test_button_still_hands_off_when_the_model_is_down():
    result = handle_turn(State(), "", client=DownClient([]), button="person")
    assert result.reply == HANDOFF_FALLBACK_REPLY
    assert "handoff_created" in kinds(result) and phase(result.state) == "closed"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print("pass:", test.__name__)
    print(f"{len(tests)} code tests passed")
