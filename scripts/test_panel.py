"""Code tests for the customer panel. No API calls and no cost.

Run: python -m scripts.test_panel
The panel is built only from recorded events, so these tests run real conversations against
the fake model (the same helpers as scripts/test_returns.py) and check what the panel shows.
"""
from bookly import web
from bookly.agent import handle_turn
from bookly.events import Event
from bookly.panel import customer_panel
from bookly.state import State
from scripts.test_returns import MAYA, PRIYA, _offered, _propose, _verified
from scripts.test_verification import FakeClient, _text, _tool_use


EMPTY = {"account": {"found": False, "order": None}, "steps": [], "handoff": None}


def _everything_shown(panel) -> str:
    return " ".join([str(panel["account"]["order"]), panel["handoff"] or ""] + panel["steps"])


def test_new_conversation_shows_nothing_done():
    assert customer_panel(()) == EMPTY


def test_found_account_is_shown_without_the_name():
    panel = customer_panel(_verified().events)
    assert panel["account"] == {"found": True, "order": "BK1042"} and panel["steps"] == []
    assert MAYA["name"].split()[0] not in _everything_shown(panel)


def test_failed_lookup_shows_nothing():
    client = FakeClient([_tool_use("BK1042", "00000"), _text("I couldn't verify that.")])
    result = handle_turn(State(), "where is BK1042, zip 00000", client=client)
    assert "verification_failed" in [e.type for e in result.state.events]
    assert customer_panel(result.state.events) == EMPTY


def test_open_offer_is_not_a_refund():
    panel = customer_panel(_offered().events)
    assert panel["steps"] == ["Returnable: The Salt Road"]  # offered is not refunded


def test_cancelled_offer_adds_nothing():
    result = handle_turn(_offered(), "Yes, but wait, is that right?",
                         client=FakeClient([_text("Yes, that is the price of the book.")]))
    assert customer_panel(result.state.events)["steps"] == ["Returnable: The Salt Road"]


def test_refund_appears_only_after_the_refund_event():
    result = handle_turn(_offered(), "yes", client=FakeClient([]))
    panel = customer_panel(result.state.events)
    assert panel["steps"] == ["Returnable: The Salt Road", "Refunded $16.00 to card ending 4821"]
    assert panel["handoff"] is None


def test_book_that_cannot_be_returned_shows_nothing():
    state = _verified("BK2001", "10027")  # Daniel; Tidewater is past the window
    client = FakeClient([_propose("BK2001", ["Tidewater"]), _text("That is past the window.")])
    result = handle_turn(state, "return Tidewater", client=client)
    assert customer_panel(result.state.events)["steps"] == []


def test_over_the_limit_shows_the_handoff_and_never_the_limit():
    state = _verified("BK3001", "60614")  # Priya, with $40 already refunded
    client = FakeClient([_propose("BK3001", ["Atlas of Small Islands"]), _text("Passed on.")])
    result = handle_turn(state, "return my book", client=client)
    panel = customer_panel(result.state.events)
    assert panel["handoff"] == "Waiting for a person on our team" and panel["steps"] == []
    shown = _everything_shown(panel)
    assert "$" not in shown and "50" not in shown and "40" not in shown
    assert PRIYA["name"].split()[0] not in shown


def test_an_event_the_panel_does_not_know_shows_nothing():
    events = (Event("some_future_event", {"secret": "internal detail"}),
              Event("tool_call", {"name": "lookup_order", "order": "BK1042"}),
              Event("model_error", {"error": "APIConnectionError"}))
    assert customer_panel(events) == EMPTY


def test_the_server_sends_the_panel_with_the_reply():
    web.conversations.clear()
    web.conversations["c1"] = _offered()
    web.client = FakeClient([])
    data = web.app.test_client().post("/api/confirm", json={"conversation_id": "c1"}).get_json()
    assert data["panel"]["steps"][-1] == "Refunded $16.00 to card ending 4821"


if __name__ == "__main__":
    import tempfile
    from pathlib import Path
    web.uat_log.LOG_DIR = Path(tempfile.mkdtemp())  # test logs go to a throwaway folder
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print("pass:", test.__name__)
    print(f"{len(tests)} code tests passed")
