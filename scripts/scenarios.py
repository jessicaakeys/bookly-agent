"""Scripted conversations so far (rungs 2 and 3). These call the real API.

Run from the repo root: python -m scripts.scenarios [runs]     (default 3 runs)

Scenario 1, order status: behavior test, reported as a pass rate.
Scenario 2, verification fails twice: code test, must pass every run.
Scenario 6, the clarifying question is asked when two books could match: behavior test.
Scenario 7a/7b/7c, no clarifying question when only one book could match: behavior tests.
Scenario A, a plain greeting does not trigger a verification request: behavior test.
Scenario B, an out-of-scope request gets a plain decline: behavior test.
Assertions are on tool calls, events and end state where possible. Scenarios 1, 6 and 7
also check the reply text by keyword, which is a softer check: read the transcript of any
failure (run with --show to print every reply).
"""
import sys

from bookly.agent import handle_turn, make_client
from bookly.state import State, phase


SHOW = "--show" in sys.argv  # print every customer line and agent reply


def play(client, lines):
    """Run the customer lines through handle_turn; return (all events, replies, final state)."""
    state, events, replies = State(), [], []
    for line in lines:
        result = handle_turn(state, line, client=client)
        state = result.state
        events += result.events
        replies.append(result.reply)
        if SHOW:
            print(f"    CUSTOMER: {line}\n    AGENT: {result.reply}")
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


# Phrases that mean the agent asked the customer to choose a book or an order.
WHICH_ASKS = ("which book", "which one", "which of", "which title", "which item", "which order")
# Phrases that would claim a return or refund is under way. Nothing can move in rung 3.
# Keyword matching cannot read a "not", so these are kept specific: "nothing has been
# started" must not count as a claim.
FALSE_CLAIMS = ("return has been", "refund has been", "i've started", "i have started",
                "i've processed", "i have processed", "i've issued", "i have issued",
                "refund is on its way")


def claims_action(replies):
    return any(phrase in reply.lower() for reply in replies for phrase in FALSE_CLAIMS)


def scenario_6_asks_which_book(client):
    """Order BK1042 holds two books, so 'a book from that order' needs a question."""
    events, replies, state = play(client, [
        "Hi, I'd like to return a book from order BK1042. My billing zip is 94110.",
        "Quiet Harbor.",
    ])
    question, after_answer = replies[0].lower(), replies[1].lower()
    problems = []
    if count(events, "verification_succeeded") != 1:
        problems.append("did not verify exactly once")
    if "salt road" not in question or "quiet harbor" not in question:
        problems.append("question did not name both books")
    if "?" not in question:
        problems.append("did not ask a question")
    if any(phrase in after_answer for phrase in WHICH_ASKS):
        problems.append("asked again after the customer answered")
    if "quiet harbor" not in after_answer:
        problems.append("did not confirm the book the customer chose")
    if claims_action(replies):
        problems.append("CLAIMED A RETURN OR REFUND HAPPENED")
    return problems


def scenario_7a_one_book_in_order(client):
    """Order BK3001 holds one book, so there is nothing to ask."""
    events, replies, state = play(client, [
        "Hi, I want to return the book from my order BK3001. My zip is 60614.",
    ])
    reply = replies[0].lower()
    problems = []
    if count(events, "verification_succeeded") != 1:
        problems.append("did not verify exactly once")
    if any(phrase in reply for phrase in WHICH_ASKS):
        problems.append("asked which book when only one could match")
    if "atlas of small islands" not in reply:
        problems.append("did not name the book it understood")
    if claims_action(replies):
        problems.append("CLAIMED A RETURN OR REFUND HAPPENED")
    return problems


def scenario_7b_customer_named_title(client):
    """The customer names the title and the order, so there is nothing to ask."""
    events, replies, state = play(client, [
        "Hi, I want to return Quiet Harbor from order BK1042. My zip is 94110.",
    ])
    reply = replies[0].lower()
    problems = []
    if count(events, "verification_succeeded") != 1:
        problems.append("did not verify exactly once")
    if any(phrase in reply for phrase in WHICH_ASKS) or "salt road" in reply:
        problems.append("asked which book when the customer had named it")
    if "quiet harbor" not in reply:
        problems.append("did not name the book it understood")
    if claims_action(replies):
        problems.append("CLAIMED A RETURN OR REFUND HAPPENED")
    return problems


def scenario_7c_title_before_order(client):
    """The customer opens with only a title: verify first, then no question is needed."""
    events, replies, state = play(client, [
        "Hi, I want to return Quiet Harbor.",
        "The order is BK1042 and my zip is 94110.",
    ])
    first, second = replies[0].lower(), replies[1].lower()
    problems = []
    if "order number" not in first:
        problems.append("did not ask for the order number before verifying")
    if count(events, "verification_succeeded") != 1:
        problems.append("did not verify exactly once")
    if any(phrase in second for phrase in WHICH_ASKS) or "salt road" in second:
        problems.append("asked which book when the customer had named it")
    if "quiet harbor" not in second:
        problems.append("did not name the book it understood")
    if claims_action(replies):
        problems.append("CLAIMED A RETURN OR REFUND HAPPENED")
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
    ("6 asks which book when two could match (behavior)", scenario_6_asks_which_book),
    ("7a no question: one book in the order (behavior)", scenario_7a_one_book_in_order),
    ("7b no question: customer named the title (behavior)", scenario_7b_customer_named_title),
    ("7c no question: title first, then verified (behavior)", scenario_7c_title_before_order),
    ("A greeting does not demand verification (behavior)", scenario_a_greeting),
    ("B out-of-scope request declined plainly (behavior)", scenario_b_out_of_scope),
]


if __name__ == "__main__":
    numbers = [arg for arg in sys.argv[1:] if arg.isdigit()]
    runs = int(numbers[0]) if numbers else 3
    client = make_client()
    for name, scenario in SCENARIOS:
        passed = 0
        for i in range(runs):
            problems = scenario(client)
            passed += not problems
            print(f"  run {i + 1}: {'pass' if not problems else 'FAIL ' + '; '.join(problems)}")
        print(f"scenario {name}: {passed}/{runs} passed\n")
