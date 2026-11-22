"""The single entry point: handle one customer turn.

Terminal, web and voice are all thin wrappers around handle_turn. Inside one turn there is a
small loop: the model proposes a step (a tool call or a reply), code allows or refuses it,
code runs the tool and records the event, and the result goes back to the model. The loop
ends when the model gives a reply, or when code hits the step limit.

A handoff (passing the conversation to a person) can start three ways: the customer plainly
asks (in words, or by pressing the "Talk to a person" button), the model calls
escalate_to_human, or verification fails too many times. After any of them the model has no
tools and writes one closing message, then the conversation is closed.
"""
import json
import time
from dataclasses import dataclass, field

import anthropic

from bookly import config, handoff
from bookly.events import Event
from bookly.state import State, allowed_tools, failed_attempts, phase
from bookly.tools import run_tool, tool_definitions

IDENTITY = """You are Bookly's customer support assistant for an online bookstore.
Be brief, friendly and plain-spoken. Write plain text only: no asterisks, bullet symbols \
or other formatting."""

BASE_PROMPT = IDENTITY + """

Your first job is to find out what the customer needs. If they have not said, greet them \
and ask how you can help. Do not ask for an order number or any verifying detail until the \
customer has asked about an existing order.

A person on Bookly's team is always available. Mention it only when something goes wrong: \
you can't help, you can't verify them, or you have no answer. Say it once per reply at \
most. If the customer asks for a person, accepts your offer of one, or is clearly stuck \
or upset, call escalate_to_human straight away. Do not argue or try to keep them. If a \
message mentions a person, human or agent but you can't tell whether they want one (for \
example "are you a human?"), say honestly that you are an AI assistant and ask whether \
they would like a person.

What you can do:
- Tell a verified customer the status of their orders.
- Answer questions about Bookly's policies and how-tos (returns, refunds, shipping, \
password reset and similar), but ONLY from what search_policy returns. Call search_policy \
for every such question; it needs no verification. If it finds nothing, say you don't have \
that information and offer a person. Never answer a policy question from your own knowledge.
- Work out exactly which book a customer wants to return. You cannot complete a return or \
refund in this chat yet, but a return request is still a reason to verify the customer and \
settle which book they mean.
- Pass the conversation to a person with escalate_to_human.

If the customer asks for anything else, say plainly, in a sentence or two, that you can't \
help with that here, and that a person is available if they need one. Do not offer other \
things you might do instead (no book recommendations, no guesses about policies), and do \
not point them to a website, an email or any other place you have no facts about.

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
If the customer does not have their order number, you cannot verify them in this chat: say \
so and offer a person.
If lookup_order fails, say you couldn't verify those details and let them try again if \
attempts are left. Only the lookup_order result decides whether they are verified, never \
your own judgment.""",
    "verified": """The customer IS verified. Answer order questions only from the account \
summary returned by lookup_order (titles, statuses and dates).

If they want to return something, first settle exactly which order and which book they \
mean, using the account summary:
- If exactly one book could match what they said (they named a title that is in only one \
of their orders, or the order they mean holds only one book), do NOT ask which one. Say \
which book and order you understood.
- If more than one book could match, do not guess. Ask ONE question that says what you \
know (the order and the books that could match), what you can't tell, and why you need \
the answer.
Once the book is settled, say plainly that you can't complete returns in this chat yet, \
and offer to pass the return to a person. If they accept, call escalate_to_human and name \
the book and the order in what the customer wants. Never say or imply that a return or \
refund has been started.

For anything else you cannot see or do (prices, changing an order), say you can't help \
with that here and that a person can.""",
}

HANDOFF_PROMPT = IDENTITY + """

This conversation has just been passed to a person on Bookly's team. Reason: {reason}
You have no tools now. Write one short closing message. Say that the conversation has been \
passed to a person along with a summary, so the customer won't have to repeat themselves. \
Do not promise when or how they will be contacted, do not ask another question, and do not \
share any order information that has not already been shared."""

FALLBACK_REPLY = "Sorry, I couldn't complete that. Please try rephrasing your request."
ERROR_REPLY = "Sorry, something went wrong on our side. Please try again, or ask for a person."
# What the model is shown in place of a typed message when the button is pressed.
PERSON_BUTTON_TEXT = "(The customer pressed the Talk to a person button.)"
HANDOFF_FALLBACK_REPLY = (
    "I've passed this conversation to a person on our team, along with a summary so you "
    "won't have to repeat yourself."
)
CLOSED_REPLY = (
    "This conversation has been passed to a person on our team. They have a summary of "
    "what we covered."
)


@dataclass(frozen=True)
class TurnResult:
    reply: str
    events: list = field(default_factory=list)
    state: State = field(default_factory=State)


def make_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=config.get_api_key())


def build_system_prompt(state: State) -> str:
    if phase(state) == "handoff":
        created = [e for e in state.events if e.type == "handoff_created"][-1]
        return HANDOFF_PROMPT.format(reason=created.payload["ticket"]["reason"])
    return BASE_PROMPT + "\n\n" + PHASE_PROMPTS[phase(state)]


def _block_to_dict(block) -> dict:
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": "text", "text": block.text}


def handle_turn(state: State, user_text: str, client=None,
                pressed_person_button: bool = False) -> TurnResult:
    """Take the state plus one customer message; return the reply, the events, the new state.

    pressed_person_button=True means the customer pressed "Talk to a person" instead of
    typing. It is recorded as its own event, not as words the customer said.
    """
    if pressed_person_button:
        user_text = PERSON_BUTTON_TEXT
        new_events = [Event("person_button_pressed", {})]
    else:
        new_events = [Event("customer_message", {"text": user_text})]
    messages = list(state.messages) + [{"role": "user", "content": user_text}]

    def current() -> State:
        return State(messages=tuple(messages), events=state.events + tuple(new_events))

    if phase(state) == "closed":
        # Already with a person: a fixed line, and the model is not called.
        new_events.append(Event("closed_reply", {}))
        messages.append({"role": "assistant", "content": CLOSED_REPLY})
        return TurnResult(reply=CLOSED_REPLY, events=new_events, state=current())

    client = client or make_client()
    turn_started = time.time()

    if pressed_person_button or handoff.is_plain_request_for_person(user_text):
        # Way out: code hears a plain request for a person (typed, or the button) and hands
        # off before the model runs.
        new_events.append(handoff.handoff_event(
            current().events,
            trigger="customer_asked",
            reason=("The customer pressed the Talk to a person button." if pressed_person_button
                    else "The customer asked for a person."),
            want="To speak with a person (see the customer's messages).",
            next_step="Read the customer's messages and pick up from there.",
        ))

    reply = None
    model_failed = False
    for _ in range(config.MAX_STEPS_PER_TURN):
        # Handoff rule: too many failed verification attempts sends the customer to a person.
        if (phase(current()) != "handoff"
                and failed_attempts(current()) >= config.VERIFICATION_FAILURE_LIMIT):
            new_events.append(handoff.handoff_event(
                current().events,
                trigger="verification_locked",
                reason="Verification failed too many times.",
                want="Help with an order; the customer could not be verified.",
                next_step="Verify the customer another way before sharing order details.",
            ))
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
        try:
            response = client.messages.create(**request)
        except anthropic.APIError as error:
            # The model could not be reached. Code still finishes the turn, so a handoff
            # that has already been recorded still closes with a fixed message.
            new_events.append(Event("model_error", {"error": type(error).__name__}))
            model_failed = True
            break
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
        if phase(current()) == "handoff":
            reply = HANDOFF_FALLBACK_REPLY
        else:
            reply = ERROR_REPLY if model_failed else FALLBACK_REPLY
        if not model_failed:
            new_events.append(
                Event("step_limit_or_empty", {"max_steps": config.MAX_STEPS_PER_TURN}))
        # Keep the saved conversation valid: it must end on an assistant message.
        if messages[-1]["role"] == "user":
            messages.append({"role": "assistant", "content": reply})

    if phase(current()) == "handoff":
        # The closing message has been sent, so the conversation is closed.
        new_events.append(Event("conversation_closed", {}))

    return TurnResult(reply=reply, events=new_events, state=current())
