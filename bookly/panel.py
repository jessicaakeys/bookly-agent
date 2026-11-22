"""The customer panel: what Bookly has done for the customer, built from the event record.

This is the customer's lens on the events. Every word is chosen here, by code, from a fixed
template; the model writes none of it. So the panel can only show a step that code recorded.

The panel has three parts:
- account: whether the customer's account has been found (the page draws it as a badge).
- steps: short lines for things done for the customer.
- handoff: a notice shown while the customer waits for a person, or None.

Two rules decide what appears in steps:
1. Only things done for the customer. A failed lookup, a search that found nothing, a book
   that can't be returned, a cancelled offer: nothing was done, so the panel says nothing and
   the chat reply carries it.
2. Only events listed below. Any other event type shows nothing, so a new event added later
   cannot reach the customer's screen by accident.

Left out on purpose: the customer's name, the refund limit, the ticket, tool names, timings.
"""
from bookly.returns import money

HANDOFF_NOTICE = "Waiting for a person on our team"


def _step(event) -> str | None:
    """The short customer-facing line for one event, or None if it is not shown."""
    p = event.payload
    if event.type == "policy_found":
        return f"Policy: {', '.join(p['sections'])}"
    if event.type == "return_eligibility_checked" and p["eligible"]:
        return f"Returnable: {', '.join(p['items'])}"
    if event.type == "refund_issued":
        return f"Refunded {money(p['amount_cents'])} to {p['destination']}"
    return None


def customer_panel(events) -> dict:
    """Everything the panel shows: the account badge, the steps done, and the handoff notice."""
    found = [e for e in events if e.type == "verification_succeeded"]

    steps = []
    for event in events:
        line = _step(event)
        if line and line not in steps:  # the same check run twice is one step to the customer
            steps.append(line)

    return {
        "account": {"found": bool(found), "order": found[0].payload["order"] if found else None},
        "steps": steps,
        "handoff": HANDOFF_NOTICE if any(e.type == "handoff_created" for e in events) else None,
    }
