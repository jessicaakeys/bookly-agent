"""The tools the model can ask for, and the code that actually runs them.

The model only proposes a tool call. Code decides whether it is allowed (state.py),
runs it here, and records what happened.
"""
from bookly import config, handoff, policy, verification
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
        "for a person, accepts your offer of one, or is stuck or upset."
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

TOOL_DEFINITIONS = {
    "lookup_order": LOOKUP_ORDER,
    "search_policy": SEARCH_POLICY,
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
    if name == "escalate_to_human":
        return _escalate_to_human(tool_input, state)
    return {"ok": False, "message": "Unknown tool."}, []


def _lookup_order(tool_input: dict, state: State):
    order_text = str(tool_input.get("order", ""))
    detail_text = str(tool_input.get("detail", ""))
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


def _escalate_to_human(tool_input: dict, state: State):
    event = handoff.handoff_event(
        state.events,
        trigger="model_escalated",
        reason=str(tool_input.get("reason", "")),
        want=str(tool_input.get("want", "")),
        next_step=str(tool_input.get("next_step", "")),
    )
    return {"ok": True, "message": "Handed off to a person."}, [event]
