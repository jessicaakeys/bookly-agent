"""The single entry point: handle one customer turn.

Terminal, web and voice are all thin wrappers around handle_turn. Inside one turn there is a
small loop: the model proposes a step (a tool call or a reply), code allows or refuses it,
code runs the tool and records the event, and the result goes back to the model. The loop
ends when the model gives a reply, or when code hits the step limit.
"""
import json
import time
from dataclasses import dataclass, field

import anthropic

from bookly import config
from bookly.events import Event
from bookly.state import State, allowed_tools, phase
from bookly.tools import run_tool, tool_definitions

BASE_PROMPT = """You are Bookly's customer support assistant for an online bookstore.
Be brief, friendly and plain-spoken.

Your first job is to find out what the customer needs. If they have not said, greet them \
and ask how you can help. Do not ask for an order number or any verifying detail until the \
customer has asked about an existing order.

Right now you can help with two things: the status of an existing order, and working out \
exactly which book a customer wants to return. You cannot complete a return or refund in \
this chat yet, but a return request is still a reason to verify the customer and settle \
which book they mean. You do not have Bookly's policies or catalog, and you cannot take \
any action on an order.

If the customer asks for anything else, say plainly, in a sentence or two, that you can't \
help with that here. Do not offer other things you might do instead (no book \
recommendations, no guesses about policies), and do not point them to a website, an email \
or any other place you have no facts about.

Never invent order details, policies, or how Bookly works (for example, where an order \
number can be found). Never claim to have done something you have not."""

PHASE_PROMPTS = {
    "unverified": """The customer is NOT verified. Do not share any order information, and do \
not imply that you have found or recognized their account before lookup_order succeeds. \
Using a name the customer gives you is fine.
Only when the customer needs information about an existing order, or wants to return \
something from one, verify them: you need \
their order number plus ONE of: the email on the order, the last four digits of the card, \
or the billing ZIP code. Ask only for what is missing, then call lookup_order.
If lookup_order fails, say you couldn't verify those details and let them try again if \
attempts are left. Only the lookup_order result decides whether they are verified, never \
your own judgment.""",
    "verified": """The customer IS verified. Answer only from the account summary returned by \
lookup_order (titles, statuses and dates).

If they want to return something, first settle exactly which order and which book they \
mean, using the account summary:
- If exactly one book could match what they said (they named a title that is in only one \
of their orders, or the order they mean holds only one book), do NOT ask which one. Say \
which book and order you understood.
- If more than one book could match, do not guess. Ask ONE question that says what you \
know (the order and the books that could match), what you can't tell, and why you need \
the answer.
Once the book is settled, say plainly that you can't complete returns in this chat yet. \
Never say or imply that a return or refund has been started, and do not promise what \
happens next.

For anything else you cannot see or do (prices, changing an order), say you can't help \
with that yet.""",
    "verification_locked": """Verification failed too many times. Do not accept more attempts and \
do not share any order information. Tell the customer you couldn't verify them and can't \
share order details in this chat.""",
}

FALLBACK_REPLY = "Sorry, I couldn't complete that. Please try rephrasing your request."


@dataclass(frozen=True)
class TurnResult:
    reply: str
    events: list = field(default_factory=list)
    state: State = field(default_factory=State)


def make_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=config.get_api_key())


def build_system_prompt(state: State) -> str:
    return BASE_PROMPT + "\n\n" + PHASE_PROMPTS[phase(state)]


def _block_to_dict(block) -> dict:
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": "text", "text": block.text}


def handle_turn(state: State, user_text: str, client=None) -> TurnResult:
    """Take the state plus one customer message; return the reply, the events, the new state."""
    client = client or make_client()
    turn_started = time.time()
    new_events = [Event("customer_message", {"text": user_text})]
    messages = list(state.messages) + [{"role": "user", "content": user_text}]

    def current() -> State:
        return State(messages=tuple(messages), events=state.events + tuple(new_events))

    reply = None
    for _ in range(config.MAX_STEPS_PER_TURN):
        allowed = allowed_tools(current())
        request = {
            "model": config.MODEL,
            "max_tokens": config.MAX_TOKENS,
            "system": build_system_prompt(current()),
            "messages": messages,
        }
        if allowed:
            request["tools"] = tool_definitions(allowed)

        call_started = time.time()
        response = client.messages.create(**request)
        call_ms = round((time.time() - call_started) * 1000)

        blocks = [b for b in response.content if b.type in ("text", "tool_use")]
        if not blocks:
            new_events.append(Event("model_empty", {"ms": call_ms}))
            break
        messages.append({"role": "assistant", "content": [_block_to_dict(b) for b in blocks]})

        tool_uses = [b for b in blocks if b.type == "tool_use"]
        if not tool_uses:
            reply = "".join(b.text for b in blocks if b.type == "text")
            new_events.append(
                Event(
                    "model_reply",
                    {
                        "text": reply,
                        "model": config.MODEL,
                        "ms": call_ms,
                        "turn_ms": round((time.time() - turn_started) * 1000),
                    },
                )
            )
            break

        results = []
        for tool_use in tool_uses:
            order = tool_use.input.get("order") if isinstance(tool_use.input, dict) else None
            new_events.append(Event("tool_call", {"name": tool_use.name, "order": order}))
            if tool_use.name not in allowed_tools(current()):
                # Guardrail: the model asked for a tool that is not on the menu right now.
                new_events.append(
                    Event("tool_refused", {"name": tool_use.name, "phase": phase(current())})
                )
                result = {"ok": False, "message": "That tool is not available right now."}
            else:
                result, tool_events = run_tool(tool_use.name, tool_use.input, current())
                new_events.extend(tool_events)
            results.append(
                {"type": "tool_result", "tool_use_id": tool_use.id, "content": json.dumps(result)}
            )
        messages.append({"role": "user", "content": results})

    if reply is None:
        reply = FALLBACK_REPLY
        new_events.append(Event("step_limit_or_empty", {"max_steps": config.MAX_STEPS_PER_TURN}))
        # Keep the saved conversation valid: it must end on an assistant message.
        if messages[-1]["role"] == "user":
            messages.append({"role": "assistant", "content": reply})

    return TurnResult(reply=reply, events=new_events, state=current())
