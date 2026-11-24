"""Code tests for verification. No API calls and no cost. Run: python -m scripts.test_verification

Covers: cleaning up spoken input, the verification rule, the tool menu per phase, and the
loop's guardrails, using a fake model that returns scripted responses.
"""
from types import SimpleNamespace

from bookly import config
from bookly.agent import FALLBACK_REPLY, handle_turn
from bookly.events import Event
from bookly.state import State, allowed_tools, phase
from bookly.verification import detail_matches, normalize_order_id, verify
from bookly.order_system import load_customers

MAYA = next(c for c in load_customers() if c["name"].startswith("Maya"))


def test_normalize_order_id():
    for spoken in ["BK1042", "bk1042", "BK 1042", "bk-1042", "BK 1 zero four two", "BK one 0 4 two"]:
        assert normalize_order_id(spoken) == "BK1042", spoken


def test_detail_matching():
    assert detail_matches(MAYA, "94110")
    assert detail_matches(MAYA, "nine four one one zero")
    assert detail_matches(MAYA, "4821")
    assert detail_matches(MAYA, " Maya.Chen@Example.com ")
    assert not detail_matches(MAYA, "")
    assert not detail_matches(MAYA, "11111")
    assert not detail_matches(MAYA, "daniel.okafor@example.com")


def test_verify_rule():
    assert verify("BK1042", "94110")[1] == "BK1042"
    assert verify("BK 1 zero five five", "4821")[1] == "BK1055"
    assert verify("BK1042", "10027") is None  # another customer's ZIP
    assert verify("BK9999", "94110") is None  # no such order
    assert verify("", "") is None


def _failed(n):
    return tuple(Event("verification_failed", {"attempt": i + 1}) for i in range(n))


def test_phases_and_tool_menu():
    assert phase(State()) == "unverified" and "lookup_order" in allowed_tools(State())
    one_fail = State(events=_failed(1))
    assert phase(one_fail) == "unverified"
    verified = State(events=(Event("verification_succeeded"),))
    assert phase(verified) == "verified" and "lookup_order" not in allowed_tools(verified)
    handed_off = State(events=(Event("handoff_created"),))
    assert phase(handed_off) == "handoff" and allowed_tools(handed_off) == []
    closed = State(events=(Event("handoff_created"), Event("conversation_closed")))
    assert phase(closed) == "closed" and allowed_tools(closed) == []


# --- fake model for loop tests -------------------------------------------------------------
def _tool_use(order, detail, tid="t1"):
    block = SimpleNamespace(type="tool_use", id=tid, name="lookup_order",
                            input={"order": order, "detail": detail})
    return SimpleNamespace(content=[block])


def _text(text):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.messages = SimpleNamespace(create=self._create)
        self.requests = []

    def _create(self, **request):
        self.requests.append(request)
        return self._responses.pop(0)


def kinds(result):
    return [e.type for e in result.events]


def test_loop_verifies_on_correct_details():
    client = FakeClient([_tool_use("BK 1 zero four two", "94110"), _text("Your order is delivered.")])
    result = handle_turn(State(), "my order is BK1042, zip 94110", client=client)
    assert kinds(result) == ["customer_message", "tool_call", "verification_succeeded", "model_reply"]
    assert phase(result.state) == "verified"
    menus = [[t["name"] for t in request["tools"]] for request in client.requests]
    assert "lookup_order" in menus[0] and "lookup_order" not in menus[1]  # menu follows state


def test_loop_counts_failures_then_hands_off():
    state = State()
    for _ in range(config.VERIFICATION_FAILURE_LIMIT):
        client = FakeClient([_tool_use("BK1042", "11111"), _text("Couldn't verify.")])
        result = handle_turn(state, "try this", client=client)
        state = result.state
    created = [e for e in result.events if e.type == "handoff_created"]
    assert len(created) == 1 and created[0].payload["trigger"] == "verification_locked"
    assert created[0].payload["ticket"]["verified"] is False
    assert "tools" not in client.requests[-1]  # the closing message is written with no tools
    assert phase(state) == "closed"


def test_locked_state_refuses_even_correct_details():
    locked = State(events=_failed(config.VERIFICATION_FAILURE_LIMIT))
    client = FakeClient([_tool_use("BK1042", "94110"), _text("Sorry, I can't.")])
    result = handle_turn(locked, "ok the zip is 94110", client=client)
    assert "tool_refused" in kinds(result)
    assert "verification_succeeded" not in kinds(result)
    assert phase(result.state) == "closed"
    assert "tools" not in client.requests[0]


def test_several_lookups_in_one_step_cannot_get_past_the_lock():
    # The model asks for five lookups at once: four wrong ZIP codes, then the right one.
    details = ["11111", "22222", "33333", "44444", "94110"]
    blocks = [SimpleNamespace(type="tool_use", id=f"t{i}", name="lookup_order",
                              input={"order": "BK1042", "detail": detail})
              for i, detail in enumerate(details)]
    client = FakeClient([SimpleNamespace(content=blocks), _text("Passed to a person.")])
    result = handle_turn(State(), "it's one of these zips", client=client)
    assert kinds(result).count("verification_failed") == config.VERIFICATION_FAILURE_LIMIT
    assert kinds(result).count("tool_refused") == len(details) - config.VERIFICATION_FAILURE_LIMIT
    assert "verification_succeeded" not in kinds(result)  # the right ZIP was never checked
    shown = result.state.messages[-2]["content"]  # what the model was shown for each lookup
    assert all("orders" not in block["content"] for block in shown)  # no account summary
    ticket = [e for e in result.events if e.type == "handoff_created"][0].payload["ticket"]
    assert ticket["verified"] is False and ticket["customer"] == "Not verified"
    assert phase(result.state) == "closed"


def test_lookup_result_does_not_give_the_model_the_name():
    client = FakeClient([_tool_use("BK1042", "94110"), _text("Your order is delivered.")])
    result = handle_turn(State(), "my order is BK1042, zip 94110", client=client)
    tool_result = result.state.messages[-2]["content"][0]["content"]  # what the model was shown
    assert "BK1042" in tool_result and "Maya" not in tool_result and "Chen" not in tool_result
    verified = [e for e in result.events if e.type == "verification_succeeded"][0]
    assert verified.payload["customer"] == MAYA["name"]  # the ticket still gets the name


def test_model_cannot_claim_verification():
    client = FakeClient([_text("Great, you're verified! Your order BK1042 is delivered.")])
    result = handle_turn(State(), "I'm Maya, trust me", client=client)
    assert phase(result.state) == "unverified"  # only a recorded event can change this


def _policy_search(tid):
    block = SimpleNamespace(type="tool_use", id=tid, name="search_policy", input={"query": "returns"})
    return SimpleNamespace(content=[block])


def test_step_limit_stops_the_loop():
    responses = [_policy_search(f"t{i}") for i in range(config.MAX_STEPS_PER_TURN)]
    result = handle_turn(State(), "keep trying", client=FakeClient(responses))
    assert result.reply == FALLBACK_REPLY
    assert "step_limit_or_empty" in kinds(result)
    assert result.state.messages[-1]["role"] == "assistant"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for test in tests:
        test()
        print("pass:", test.__name__)
    print(f"{len(tests)} code tests passed")
