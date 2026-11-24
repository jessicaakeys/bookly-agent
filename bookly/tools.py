"""The tools the model can ask for, and the code that actually runs them.

The model only proposes a tool call. Code decides whether it is allowed (state.py),
runs it here, and records what happened.
"""
from bookly import config, handoff, payments, policy, returns, verification
from bookly.events import Event
from bookly.order_system import account_summary
from bookly.state import State, failed_attempts

LOOKUP_ORDER = {
    "name": "lookup_order",
    "description": (
        "Verify the customer and look up their orders. Call it once you have BOTH an order "
        "number and one verifying detail. Pass what the customer said, exactly as they said it."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "order": {"type": "string", "description": "The order number, e.g. BK1042."},
            "detail": {
                "type": "string",
                "description": "One of: the email on the order, the last four digits of the "
                "card, or the billing ZIP code.",
            },
        },
        "required": ["order", "detail"],
    },
}

SEARCH_POLICY = {
    "name": "search_policy",
    "description": (
        "Search Bookly's policy file. Call it for every question about policies or how-tos "
        "(returns, refunds, shipping, password reset and similar). Needs no verification."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The customer's question in a few words."},
        },
        "required": ["query"],
    },
}

ESCALATE_TO_HUMAN = {
    "name": "escalate_to_human",
    "description": (
        "Pass this conversation to a person on Bookly's team. Call it when the customer asks "
        "for a person, in any words, or accepts your offer of one."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "reason": {"type": "string", "description": "Why you are handing off."},
            "want": {
                "type": "string",
                "description": "What the customer wants, with the order and book if known.",
            },
            "next_step": {"type": "string", "description": "What the person should do first."},
        },
        "required": ["reason", "want", "next_step"],
    },
}

_RETURN_INPUT = {
    "type": "object",
    "properties": {
        "order": {"type": "string", "description": "The order number, e.g. BK1042."},
        "items": {
            "type": "array",
            "items": {"type": "string"},
            "description": "The exact title of each book to return, from the account summary.",
        },
    },
    "required": ["order", "items"],
}

CHECK_RETURN_ELIGIBILITY = {
    "name": "check_return_eligibility",
    "description": (
        "Check whether books from one of the customer's orders can be returned for a refund. "
        "Use it when the customer asks WHETHER something can be returned. It offers nothing."
    ),
    "input_schema": _RETURN_INPUT,
}

PROPOSE_RETURN = {
    "name": "propose_return",
    "description": (
        "Offer the customer a refund for books they want to return. Use it once you know "
        "exactly which order and which book(s). The system checks the rules, works out the "
        "amount, and shows the customer the exact offer to confirm. You do not state the offer."
    ),
    "input_schema": _RETURN_INPUT,
}

TOOL_DEFINITIONS = {
    "lookup_order": LOOKUP_ORDER,
    "search_policy": SEARCH_POLICY,
    "check_return_eligibility": CHECK_RETURN_ELIGIBILITY,
    "propose_return": PROPOSE_RETURN,
    "escalate_to_human": ESCALATE_TO_HUMAN,
}


def tool_definitions(names: list) -> list:
    return [TOOL_DEFINITIONS[name] for name in names]


def run_tool(name: str, tool_input: dict, state: State):
    """Run an allowed tool. Returns (result for the model, events to record)."""
    if name == "lookup_order":
        return _lookup_order(tool_input, state)
    if name == "search_policy":
        return _search_policy(tool_input)
    if name == "check_return_eligibility":
        return _return_tool(tool_input, state, propose=False)
    if name == "propose_return":
        return _return_tool(tool_input, state, propose=True)
    if name == "escalate_to_human":
        return _escalate_to_human(tool_input, state)
    return {"ok": False, "message": "Unknown tool."}, []


def _lookup_order(tool_input: dict, state: State):
    order_text = str(tool_input.get("order", ""))
    detail_text = str(tool_input.get("detail", ""))
    if failed_attempts(state) >= config.VERIFICATION_FAILURE_LIMIT:
        # The lock. The model can ask for several lookups in one step, so the limit is
        # checked here, before every single lookup, and not only between steps. The details
        # are not checked at all, and the answer is the same generic one.
        event = Event("tool_refused", {"name": "lookup_order", "reason": "verification_locked"})
        return {"ok": False, "message": "I couldn't verify those details.",
                "attempts_left": 0}, [event]
    verified = verification.verify(order_text, detail_text)
    if verified is not None:
        customer, order_id = verified
        event = Event("verification_succeeded", {"order": order_id, "customer": customer["name"]})
        return {"ok": True, **account_summary(customer)}, [event]

    attempt = failed_attempts(state) + 1
    event = Event(
        "verification_failed",
        {"order": verification.normalize_order_id(order_text), "attempt": attempt},
    )
    # One generic message whether the order or the detail was wrong.
    result = {
        "ok": False,
        "message": "I couldn't verify those details.",
        "attempts_left": max(0, config.VERIFICATION_FAILURE_LIMIT - attempt),
    }
    return result, [event]


def _search_policy(tool_input: dict):
    query = str(tool_input.get("query", ""))
    sections = policy.search(query)
    if sections:
        event = Event("policy_found", {"query": query, "sections": [s["title"] for s in sections]})
        return {"ok": True, "sections": sections}, [event]
    result = {
        "ok": False,
        "message": "No policy section matches. Tell the customer you don't have that "
        "information and offer a person. Do not answer from your own knowledge.",
    }
    return result, [Event("policy_no_match", {"query": query})]


def _return_tool(tool_input: dict, state: State, propose: bool):
    """Both return tools run the same eligibility rule. Only propose_return records an offer.

    The customer is taken from the recorded verification, never from the model's input, and
    the amount comes from the mock data. The model supplies only an order and titles.
    """
    customer = returns.verified_customer(state.events)
    if customer is None:
        return {"ok": False, "message": "The customer is not verified."}, []
    check = returns.eligibility(customer, tool_input.get("order", ""), tool_input.get("items"))
    events = [Event("return_eligibility_checked", {
        "order": check.get("order"), "items": check.get("items"),
        "eligible": check["eligible"], "reason": check.get("reason"),
    })]

    if check.get("reason") == "over_limit":
        # Handoff rule: a refund over the limit goes to a person. Code hands off here; it
        # does not wait for the model to decide. The model is not told the limit.
        events.append(handoff.handoff_event(
            state.events + tuple(events),
            trigger="refund_over_limit",
            reason="This refund needs approval from a person.",
            want=(f"Return {', '.join(check['items'])} from order {check['order']}: a refund "
                  f"of {returns.money(check['amount_cents'])}."),
            next_step=(f"Approve or decline. Already refunded to this customer: "
                       f"{returns.money(payments.refunded_total_cents(customer))}; the "
                       f"assistant's limit is {returns.money(config.REFUND_LIMIT_CENTS)}."),
        ))
        return {"ok": False, "eligible": False, "message": check["message"]}, events

    if not check["eligible"]:
        return {"ok": True, "eligible": False, "reason": check["reason"],
                "message": check["message"]}, events

    amount = returns.money(check["amount_cents"])
    if not propose:
        return {"ok": True, "eligible": True, "order": check["order"], "items": check["items"],
                "refund_amount": amount,
                "message": "Eligible. Nothing has been offered yet. If the customer wants to "
                           "go ahead, call propose_return."}, events

    events.append(Event("return_proposed", {
        "order": check["order"], "items": check["items"],
        "amount_cents": check["amount_cents"], "destination": check["destination"],
        "return_required": False,  # mock policy: the customer keeps the book
    }))
    return {"ok": True, "message": "The system has shown the customer the exact offer and "
                                   "is waiting for their confirmation."}, events


def _escalate_to_human(tool_input: dict, state: State):
    event = handoff.handoff_event(
        state.events,
        trigger="model_escalated",
        reason=str(tool_input.get("reason", "")),
        want=str(tool_input.get("want", "")),
        next_step=str(tool_input.get("next_step", "")),
    )
    return {"ok": True, "message": "Handed off to a person."}, [event]
