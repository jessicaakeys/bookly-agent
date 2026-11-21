"""The tools the model can ask for, and the code that actually runs them.

The model only proposes a tool call. Code decides whether it is allowed (state.py),
runs it here, and records what happened.
"""
from bookly import config, verification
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

TOOL_DEFINITIONS = {"lookup_order": LOOKUP_ORDER}


def tool_definitions(names: list) -> list:
    return [TOOL_DEFINITIONS[name] for name in names]


def run_tool(name: str, tool_input: dict, state: State):
    """Run an allowed tool. Returns (result for the model, events to record)."""
    if name == "lookup_order":
        return _lookup_order(tool_input, state)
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
