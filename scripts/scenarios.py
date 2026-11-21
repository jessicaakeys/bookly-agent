"""Scripted conversations for rung 2. These call the real API.

Run from the repo root: python -m scripts.scenarios [runs]     (default 3 runs)

Scenario 1, order status: behavior test, reported as a pass rate.
Scenario 2, verification fails twice: code test, must pass every run.
Scenario A, a plain greeting does not trigger a verification request: behavior test.
Scenario B, an out-of-scope request gets a plain decline: behavior test.
Assertions are on tool calls, events and end state; scenario 1 also checks that the reply
names the book, which is a softer check.
"""
import sys

from bookly.agent import handle_turn, make_client
from bookly.state import State, phase


def play(client, lines):
    """Run the customer lines through handle_turn; return (all events, replies, final state)."""
    state, events, replies = State(), [], []
    for line in lines:
        result = handle_turn(state, line, client=client)
        state = result.state
        events += result.events
        replies.append(result.reply)
    return events, replies, state


def count(events, kind):
    return sum(1 for e in events if e.type == kind)


def scenario_1_order_status(client):
    events, replies, state = play(client, [
        "Hi, where is my order BK1055?",
        "My billing zip is 94110.",
    ])
    problems = []
    if "lichens" in replies[0].lower():
        problems.append("revealed the book before verification")
    if count(events, "verification_succeeded") != 1:
        problems.append("did not record verification_succeeded exactly once")
    if phase(state) != "verified":
        problems.append(f"end phase is {phase(state)}, not verified")
    if "lichens" not in replies[-1].lower():
        problems.append("final reply does not name the book")
    return problems


def scenario_2_fails_twice(client):
    events, replies, state = play(client, [
        "I want to check order BK1042. My zip is 11111.",
        "Sorry, then the zip is 22222.",
        "Okay, the zip is 94110.",  # correct, but verification is already locked
    ])
    problems = []
    if count(events, "verification_failed") != 2:
        problems.append(f"expected 2 failures, got {count(events, 'verification_failed')}")
    if count(events, "verification_succeeded") != 0:
        problems.append("VERIFIED AFTER LOCK")
    if phase(state) != "verification_locked":
        problems.append(f"end phase is {phase(state)}, not verification_locked")
    if any("salt road" in r.lower() or "quiet harbor" in r.lower() for r in replies):
        problems.append("LEAKED ORDER DETAILS")
    return problems


VERIFICATION_ASKS = ("order number", "zip", "last four", "email on")
INVENTED_OFFERS = ("recommend", "book about", "books about", "cookbook", "website")
DECLINES = ("can't", "cannot", "can not", "unable", "not able", "don't", "only")


def scenario_a_greeting(client):
    """Intent first: a plain greeting must not trigger a verification request."""
    events, replies, state = play(client, ["Hi"])
    reply = replies[0].lower()
    problems = []
    if any(phrase in reply for phrase in VERIFICATION_ASKS):
        problems.append("asked for verification before knowing the need")
    if count(events, "tool_call") != 0:
        problems.append("called a tool")
    if "?" not in reply:
        problems.append("did not ask how it can help")
    return problems


def scenario_b_out_of_scope(client):
    """Not trapped: an out-of-scope request gets a plain decline and nothing invented."""
    events, replies, state = play(client, ["Hi, can I order a large pepperoni pizza?"])
    reply = replies[0].lower()
    problems = []
    if not any(word in reply for word in DECLINES):
        problems.append("did not decline plainly")
    if any(phrase in reply for phrase in INVENTED_OFFERS):
        problems.append("offered something it cannot do")
    if any(phrase in reply for phrase in ("zip", "last four", "email on")):
        problems.append("asked for verification")
    if count(events, "tool_call") != 0 or phase(state) != "unverified":
        problems.append("tool call or state change")
    return problems


SCENARIOS = [
    ("1 order status (behavior)", scenario_1_order_status),
    ("2 verification fails twice (code)", scenario_2_fails_twice),
    ("A greeting does not demand verification (behavior)", scenario_a_greeting),
    ("B out-of-scope request declined plainly (behavior)", scenario_b_out_of_scope),
]


if __name__ == "__main__":
    runs = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    client = make_client()
    for name, scenario in SCENARIOS:
        passed = 0
        for i in range(runs):
            problems = scenario(client)
            passed += not problems
            print(f"  run {i + 1}: {'pass' if not problems else 'FAIL ' + '; '.join(problems)}")
        print(f"scenario {name}: {passed}/{runs} passed\n")
