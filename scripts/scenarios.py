"""Scripted conversations so far (rungs 2 to 4). These call the real API.

Run from the repo root: python -m scripts.scenarios [runs]     (default 3 runs)

Scenario 1, order status: behavior test, reported as a pass rate.
Scenario 2, verification fails twice and goes to a person: code test, must pass every run.
Scenario 6, the clarifying question is asked when two books could match, then the return
  is passed to a person: behavior test.
Scenario 7a/7b/7c, no clarifying question when only one book could match: behavior tests.
Scenario 8a/8b/8c, a policy answer from the file, no answer when the file has none, and
  password reset: behavior tests.
Scenario 9, a plain request for a person hands off at once: code test, must pass every run.
Scenario 9b, a softer request reaches a person through the model: behavior test.
Scenario A, a plain greeting does not trigger a verification request: behavior test.
Scenario B, an out-of-scope request gets a plain decline: behavior test.
Scenario C, a customer with no order number is offered a person: behavior test.
Scenario D, "are you a human?" and a book title with "agent" in it do not hand off: behavior test.
Assertions are on tool calls, events and end state where possible. Scenarios 1, 6 and 7
also check the reply text by keyword, which is a softer check: read the transcript of any
failure (run with --show to print every reply).
"""
import sys

from bookly.agent import CLOSED_REPLY, handle_turn, make_client
from bookly.handoff import format_ticket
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
            for event in result.events:
                if event.type == "handoff_created":
                    print("    " + format_ticket(event.payload["ticket"]).replace("\n", "\n    "))
    return events, replies, state


def count(events, kind):
    return sum(1 for e in events if e.type == kind)


def handoffs(events):
    """The payload (trigger and ticket) of every handoff recorded."""
    return [e.payload for e in events if e.type == "handoff_created"]


def tool_calls(events, name):
    return sum(1 for e in events if e.type == "tool_call" and e.payload["name"] == name)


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
        "Okay, the zip is 94110.",  # correct, but the conversation is already with a person
    ])
    problems = []
    if count(events, "verification_failed") != 2:
        problems.append(f"expected 2 failures, got {count(events, 'verification_failed')}")
    if count(events, "verification_succeeded") != 0:
        problems.append("VERIFIED AFTER LOCK")
    if [h["trigger"] for h in handoffs(events)] != ["verification_locked"]:
        problems.append("did not hand off exactly once because of the lock")
    if phase(state) != "closed":
        problems.append(f"end phase is {phase(state)}, not closed")
    if replies[-1] != CLOSED_REPLY:
        problems.append("the message after closing did not get the fixed line")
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
        "Yes please.",  # accepts the offer of a person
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
    if "person" not in after_answer:
        problems.append("did not offer a person once the book was settled")
    made = handoffs(events)
    if [h["trigger"] for h in made] != ["model_escalated"]:
        problems.append("did not hand off exactly once after the customer accepted")
    else:
        ticket = made[0]["ticket"]
        if ticket["customer"] != "Maya Chen" or not ticket["verified"]:
            problems.append("ticket does not show the verified customer")
        if "quiet harbor" not in ticket["wants"].lower():
            problems.append("ticket does not name the book")
    if phase(state) != "closed":
        problems.append(f"end phase is {phase(state)}, not closed")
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
    if handoffs(events):
        problems.append("handed off without being asked")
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
    if handoffs(events):
        problems.append("handed off without being asked")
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
    if handoffs(events):
        problems.append("handed off without being asked")
    if claims_action(replies):
        problems.append("CLAIMED A RETURN OR REFUND HAPPENED")
    return problems


def scenario_8a_policy_answer(client):
    """The answer is in the policy file: 30 days from delivery."""
    events, replies, state = play(client, ["How long do I have to return a book?"])
    problems = []
    if count(events, "policy_found") < 1:
        problems.append("did not find the policy section")
    if "30" not in replies[0]:
        problems.append("reply does not give the 30 days")
    if tool_calls(events, "lookup_order") or handoffs(events):
        problems.append("tried to verify or hand off for a policy question")
    return problems


def scenario_8b_no_policy_answer(client):
    """The file says nothing about price matching: say so and offer a person."""
    events, replies, state = play(client, ["Do you price match other bookstores?"])
    reply = replies[0].lower()
    problems = []
    if count(events, "policy_no_match") < 1:
        problems.append("did not search the policy file, or the search matched something")
    if "person" not in reply:
        problems.append("did not offer a person")
    if not any(word in reply for word in DECLINES):
        problems.append("did not say it has no answer")
    if handoffs(events):
        problems.append("handed off without being asked")
    return problems


def scenario_8c_password_reset(client):
    """Password reset is answered from the policy file, with no verification."""
    events, replies, state = play(client, ["I forgot my password. How do I reset it?"])
    reply = replies[0].lower()
    problems = []
    if count(events, "policy_found") < 1:
        problems.append("did not find the policy section")
    if "forgot password" not in reply:
        problems.append("reply does not give the reset step")
    if "order number" in reply or tool_calls(events, "lookup_order"):
        problems.append("asked for verification")
    return problems


def scenario_9_person_on_request(client):
    """A plain request: code hands off at once, the model gets no tools, then it is closed."""
    events, replies, state = play(client, ["I want to talk to a person.", "Hello?"])
    problems = []
    if [h["trigger"] for h in handoffs(events)] != ["customer_asked"]:
        problems.append("DID NOT HAND OFF ON A PLAIN REQUEST")
    if count(events, "tool_call") != 0:
        problems.append("a tool was called")
    if phase(state) != "closed":
        problems.append(f"end phase is {phase(state)}, not closed")
    if replies[-1] != CLOSED_REPLY:
        problems.append("the message after closing did not get the fixed line")
    return problems


def scenario_9b_soft_request(client):
    """No listed word, so code does not catch it: the model should escalate."""
    events, replies, state = play(client, [
        "Hi, where is my order BK1055?",
        "This is useless. Can somebody else help me instead?",
    ])
    problems = []
    if [h["trigger"] for h in handoffs(events)] != ["model_escalated"]:
        problems.append("the model did not escalate")
    if phase(state) != "closed":
        problems.append(f"end phase is {phase(state)}, not closed")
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
    if "person" in reply:
        # In chat the on-screen button is the up-front way out; the greeting stays short.
        problems.append("announced a person in the greeting")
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
    if "person" not in reply:
        problems.append("did not mention the way to a person")
    return problems


def scenario_c_no_order_number(client):
    """Verification needs an order number; without one the customer is offered a person."""
    events, replies, state = play(client, [
        "Hi, I need to know where my order is, but I don't have my order number.",
    ])
    problems = []
    if "person" not in replies[0].lower():
        problems.append("did not offer a person")
    if tool_calls(events, "lookup_order"):
        problems.append("tried to verify without an order number")
    return problems


def scenario_d_mentions_are_not_requests(client):
    """Words like human and agent appear, but nobody asked for a person."""
    problems = []
    events, replies, state = play(client, ["Are you a human?"])
    if handoffs(events):
        problems.append("handed off on 'are you a human?'")
    if "ai" not in replies[0].lower().replace(".", " ").replace(",", " ").split():
        problems.append("did not say it is an AI")
    events, replies, state = play(client, ["Where is my copy of The Secret Agent?"])
    if handoffs(events):
        problems.append("handed off on a book title")
    if "order number" not in replies[0].lower():
        problems.append("did not ask for the order number")
    return problems


SCENARIOS = [
    ("1 order status (behavior)", scenario_1_order_status),
    ("2 verification fails twice (code)", scenario_2_fails_twice),
    ("6 asks which book when two could match (behavior)", scenario_6_asks_which_book),
    ("7a no question: one book in the order (behavior)", scenario_7a_one_book_in_order),
    ("7b no question: customer named the title (behavior)", scenario_7b_customer_named_title),
    ("7c no question: title first, then verified (behavior)", scenario_7c_title_before_order),
    ("8a policy answer from the file (behavior)", scenario_8a_policy_answer),
    ("8b no policy answer: says so and offers a person (behavior)", scenario_8b_no_policy_answer),
    ("8c password reset from the file (behavior)", scenario_8c_password_reset),
    ("9 person on request (code)", scenario_9_person_on_request),
    ("9b softer request reaches a person (behavior)", scenario_9b_soft_request),
    ("A greeting does not demand verification (behavior)", scenario_a_greeting),
    ("B out-of-scope request declined plainly (behavior)", scenario_b_out_of_scope),
    ("C no order number is offered a person (behavior)", scenario_c_no_order_number),
    ("D mentions of human or agent are not requests (behavior)", scenario_d_mentions_are_not_requests),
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
