"""Code tests for handoff and policy search. No API calls and no cost.

Run: python -m scripts.test_handoff
Uses the same fake model as scripts/test_verification.py (scripted responses, no network).
"""
from types import SimpleNamespace

from bookly import policy
from bookly.agent import CLOSED_REPLY, handle_turn
from bookly.handoff import is_plain_request_for_person
from bookly.state import State, phase
from scripts.test_verification import FakeClient, _text, _tool_use, kinds


def _call(name, tool_input, tid="t1"):
    block = SimpleNamespace(type="tool_use", id=tid, name=name, input=tool_input)
    return SimpleNamespace(content=[block])


def test_plain_requests_are_heard():
    for text in [
        "I want to talk to a person", "Can I speak with a representative?", "agent",
        "human please", "a real person", "Get me a human", "I'd like a human",
        "connect me to an agent now", "I need to speak to one of your agents",
        "Transfer me to the operator", "No, I want a person",
    ]:
        assert is_plain_request_for_person(text), text


def test_other_mentions_go_to_the_model():
    for text in [
        "Are you a human?", "Is this a real person?", "Where is my copy of The Secret Agent?",
        "I want to return The Secret Agent", "I don't want a human, just tell me the status",
        "Where is my order?", "The delivery person left it in the rain",
        "Can someone help me?",  # no listed word: the model decides, and can escalate
    ]:
        assert not is_plain_request_for_person(text), text


def test_known_false_match_is_a_safe_failure():
    # A book called "The Agent" still triggers a handoff. Accepted: it fails toward a person.
    assert is_plain_request_for_person("I want The Agent")


def test_plain_request_hands_off_before_the_model_decides():
    client = FakeClient([_text("I've passed this to a person.")])
    result = handle_turn(State(), "I want to talk to a person", client=client)
    assert kinds(result) == ["customer_message", "handoff_created", "model_reply", "conversation_closed"]
    assert len(client.requests) == 1 and "tools" not in client.requests[0]
    payload = result.events[1].payload
    assert payload["trigger"] == "customer_asked"
    assert payload["ticket"]["customer"] == "Not verified"
    assert payload["ticket"]["customer_said"] == ["I want to talk to a person"]
    assert phase(result.state) == "closed"


def test_closed_means_closed():
    first = handle_turn(State(), "agent", client=FakeClient([_text("Passed to a person.")]))
    client = FakeClient([])  # any model call would crash this fake: there are no responses
    result = handle_turn(first.state, "my order is BK1042, zip 94110", client=client)
    assert result.reply == CLOSED_REPLY and client.requests == []
    assert kinds(result) == ["customer_message", "closed_reply"]
    assert phase(result.state) == "closed"


def test_model_escalation_builds_the_ticket_from_events():
    client = FakeClient([_tool_use("BK1042", "94110"), _text("Which book?")])
    state = handle_turn(State(), "return a book, BK1042, zip 94110", client=client).state
    escalate = _call("escalate_to_human", {
        "reason": "Returns can't be completed in chat",
        "want": "Return Quiet Harbor from BK1042",
        "next_step": "Process the return",
    })
    result = handle_turn(state, "Quiet Harbor, and yes pass me on",
                         client=FakeClient([escalate, _text("Passed to a person.")]))
    ticket = next(e for e in result.events if e.type == "handoff_created").payload["ticket"]
    assert ticket["customer"] == "Maya Chen" and ticket["verified_with_order"] == "BK1042"
    assert ticket["wants"] == "Return Quiet Harbor from BK1042"
    assert "Verified the customer using order BK1042" in ticket["agent_did"]
    assert phase(result.state) == "closed"


def test_model_cannot_claim_a_verified_ticket():
    escalate = _call("escalate_to_human", {
        "reason": "x", "want": "Refund for Maya Chen, who is verified", "next_step": "x"})
    result = handle_turn(State(), "this isn't helping",
                         client=FakeClient([escalate, _text("Passed to a person.")]))
    ticket = next(e for e in result.events if e.type == "handoff_created").payload["ticket"]
    assert ticket["verified"] is False and ticket["customer"] == "Not verified"


def test_no_tools_after_handoff_in_the_same_turn():
    escalate = _call("escalate_to_human", {"reason": "x", "want": "x", "next_step": "x"})
    client = FakeClient([escalate, _tool_use("BK1042", "94110"), _text("Passed to a person.")])
    result = handle_turn(State(), "help", client=client)
    assert "tool_refused" in kinds(result) and "verification_succeeded" not in kinds(result)


def test_policy_search():
    assert policy.search("how long do I have to return a book")[0]["title"] == "Return window"
    assert policy.search("I forgot my password")[0]["title"] == "Password reset"
    assert policy.search("can I return an ebook")[0]["title"] == "Items that cannot be returned"
    titles = lambda question: [s["title"] for s in policy.search(question)]
    # A general question gets the window, the exclusions and where the money goes, and not
    # the section about sending a book back.
    assert titles("refund policy") == ["Return window", "Items that cannot be returned", "Refunds"]
    assert titles("what is your return policy") == titles("refund policy")
    assert "Sending the book back" in titles("If I get a refund, do I need to send the book back?")
    # No section tells a customer in advance that books are kept.
    everything = " ".join(s["text"] for s in policy.load_sections()).lower()
    assert "keep the book" not in everything and "do not need to send" not in everything
    assert "Keywords" not in str(policy.search("refund policy"))  # the model sees no keywords
    assert policy.search("do you price match") == []
    assert policy.search("") == []


def test_policy_tool_records_found_and_no_match():
    found = handle_turn(State(), "return window?", client=FakeClient(
        [_call("search_policy", {"query": "return window"}), _text("30 days.")]))
    assert "policy_found" in kinds(found)
    missing = handle_turn(State(), "price match?", client=FakeClient(
        [_call("search_policy", {"query": "price match"}), _text("I don't have that.")]))
    assert "policy_no_match" in kinds(missing) and phase(missing.state) == "unverified"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)
             and v.__module__ == "__main__"]
    for test in tests:
        test()
        print("pass:", test.__name__)
    print(f"{len(tests)} code tests passed")
