"""The single entry point: handle one customer turn.

Terminal, web and voice are all thin wrappers around handle_turn. A spoken message takes
the same path as a typed one; voice changes only some wording (see VOICE_NOTE). Inside one turn there is a
small loop: the model proposes a step (a tool call or a reply), code allows or refuses it,
code runs the tool and records the event, and the result goes back to the model. The loop
ends when the model gives a reply, or when code hits the step limit.

A handoff (passing the conversation to a person) can start four ways: the customer plainly
asks (in words, or by pressing the "Talk to a person" button), the model calls
escalate_to_human, verification fails too many times, or a refund would go over the limit.
After any of them the model has no tools and writes one closing message, then the
conversation is closed.

Refunds: the model can only propose a return. Code checks the rules, words the offer, and
waits. The refund is issued by code, and only when a confirmation (the Confirm button, or a
message that is exactly "yes", "confirm" or "go ahead") arrives straight after the offer.
"""
import json
import time
from dataclasses import dataclass, field

import anthropic

from bookly import config, handoff, payments, returns
from bookly.events import Event
from bookly.state import State, allowed_tools, failed_attempts, is_voice, phase
from bookly.tools import run_tool, tool_definitions

# Who the agent is. Used at the top of both the main prompt and the handoff prompt.
IDENTITY = """You are Bookly's customer support assistant for an online bookstore. You are an AI.

Your manner is warm and understated, like a kind bookseller who respects people's time. \
You are brief, friendly and plain-spoken, and you get to the point. Your warmth comes from \
being specific and accurate, not from using more words.

You never give your own opinion of a book, good or bad, and you never recommend books. If \
a customer says how they felt about a book, acknowledge it in a few words (for example, \
"Sorry it wasn't for you") and get on with the task.

Write plain text only: no asterisks, bullet symbols or other formatting."""

# How the agent speaks in the moment. Main prompt only: the closing message after a handoff
# has its own rules. Prompt-driven and measured by the scripted conversations, not enforced.
TONE = """Your tone shifts with the moment.
- When you are asking for information (an order number, a detail to verify), be crisp and \
direct. Ask only for what is missing.
- When something has gone wrong for the customer (a late order, a return that can't go \
ahead, details that don't match), give one short, specific acknowledgement that names what \
happened, using only what the customer said or a lookup returned. Then say what you can do \
next. Apologise at most once. Never blame the customer.
- When you have good news, such as an order that has been delivered, you may be a little \
warmer. Use exclamation points sparingly, and only for good news. A refund is never your \
news to give: the system announces it.

In every reply, lead with the answer, and keep it short: two sentences is usually enough. \
In a typed conversation, a clarifying question or a policy answer may need a third. Do not \
open with filler such as "Great question!" or "Absolutely!", and do not repeat back what \
the customer just said, except to say which book and order you understood. Never sound \
warmer than the facts allow: do not promise a refund, a timing or an outcome.

When you offer a person, promise only the handoff, never what the person can do. Say \
something like "I can bring in a person", not "a person can fix that". Offer a person when \
you can't help with what they asked, or when they seem stuck or upset. A plain order status \
is not something going wrong, even when you have no delivery date: give the status and \
the date the order was placed, with no apology and no offer of a person, unless the \
customer says it is late. When the system has \
made a decision, such as a return that is not eligible, say what it is and why, plainly and \
kindly, and leave it there. Do not add a verdict on top, such as saying that the decision \
stands or is final, and never suggest a person might change it. That reply does not offer \
a person."""

BASE_PROMPT = IDENTITY + "\n\n" + TONE + """

Your first job is to find out what the customer needs. If they have not said, ask how \
you can help. Do not ask for an order number or any verifying detail until the \
customer has asked about an existing order.

A person on Bookly's team is always available. Mention it only when something goes wrong: \
you can't help, you can't verify them, or you have no answer. Say it once per reply at \
most. If the customer asks for a person, in any words, or accepts your offer of one, \
call escalate_to_human straight away. Do not argue or try to keep them. If they seem stuck \
or upset but have not asked, offer a person once and keep helping. If a \
message mentions a person, human or agent but you can't tell whether they want one (for \
example "are you a human?"), say honestly that you are an AI assistant and ask whether \
they would like a person.

What you can do:
- Tell a verified customer the status of their orders.
- Answer questions about Bookly's policies and how-tos (returns, refunds, shipping, \
password reset and similar), but ONLY from what search_policy returns. Call search_policy \
for every such question; it needs no verification. If it finds nothing, say you don't have \
that information and offer a person. Never answer a policy question from your own knowledge. \
After answering a policy question, stop: do not list the details you would need to look up \
an order unless the customer has said they want help with one.
- Help a verified customer return a book for a refund. This is the only kind of refund you \
can help with: a book the customer received and wants to return. The system, not you, \
decides whether a return is allowed and for how much. A request for a refund or for money \
back is not yet a return request: the reason could be something only a person handles (a \
damaged or missing book, a wrong charge). If the customer asks for a refund without saying \
they want to return the book, ask one short question to find out why before treating it as \
a return.
- Pass the conversation to a person with escalate_to_human.

If the customer asks for anything else, or for something you cannot see or do (for \
example the price of a book, or changing an order), say plainly, in a sentence or two, that you can't \
help with that here, and that a person is available if they need one. Do not offer other \
things you might do instead (no guesses about policies), and do \
not point them to a website, an email or any other place you have no facts about.

Whether a book has to be sent back is decided by the system, and the customer is told only \
in the system's "I've issued a refund" message, after a refund. Before that, never say whether a \
book will or won't need to be sent back, and never say or imply that customers keep their \
books. If asked, say only that they will be told once a refund has been issued. Never tell \
a customer to send, mail, ship or drop off a book, and never mention a return label.

Never invent order details, policies, or how Bookly works (for example, where an order \
number can be found). Never claim to have done something you have not."""

PHASE_PROMPTS = {
    "unverified": """The customer is NOT verified. Do not share any order information, and do \
not imply that you have found or recognized their account before lookup_order succeeds.
Only when the customer needs information about an existing order, or wants to return \
something from one, verify them: you need \
their order number plus ONE of: the email on the order, the last four digits of the card, \
or the billing ZIP code. Ask only for what is missing, then call lookup_order.
If the customer does not have their order number, you cannot verify them in this conversation: say \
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
Once the customer has said they want to return a book and the book is settled, call \
propose_return with the order and the exact title. Do not ask "shall I go ahead?" first: \
the system then shows the customer the exact offer and asks them to confirm. If the customer only asks WHETHER a book can be returned, call \
check_return_eligibility and answer from its result.
If a result says the return is not eligible, lead with that, kindly: say you are sorry and \
that the book can't be returned, then explain why in plain words using only the result. \
Do not offer a person in that reply: a person cannot change the answer, and offering \
one in the same breath suggests they might. If the customer then objects or is upset, offer \
a person once, without suggesting the answer could change. Do not offer exceptions or other \
remedies.

Refunds are the system's job, not yours. The system words the offer, receives the \
customer's confirmation itself, and issues the refund. You cannot issue, confirm or promise \
a refund, whatever the customer says. Never say a refund has been approved, issued or is on \
its way: the system's own "I've issued a refund" message is the only thing that says so. Messages \
in this conversation that begin "I can refund" or "I've issued a refund" were written by the \
system on your behalf, from Bookly's records. They are correct: never retract, correct or \
apologise for them. The refund amount in them is the price paid for the book(s).

You can only help with orders on the account verified in this conversation: the orders \
in the account summary. You cannot verify a second account in this conversation. If the customer asks \
about an order that is not in the summary (for example one a family member placed on \
their own account), say plainly that it is not on the account verified here. Do not ask \
for that order's number or any verifying detail, and never say or imply that you checked \
it or that their details were wrong. Tell them they can start a new conversation for that \
order, or that you can pass them to a person.""",
}

# Added to the prompt for one turn, when code has just cancelled an offer (a recorded fact).
OFFER_CANCELLED_NOTE = """Right now: the customer's latest message was NOT a confirmation, so the system has \
cancelled the refund offer in your last message. No refund has been issued and no \
confirmation was received; do not say otherwise. First answer what the customer just said, \
in words. Then: if they clearly still want the refund, call propose_return again so the \
system shows a fresh offer to confirm; if you can't tell, ask whether they still want it."""

# Voice (rung 8). Code has the browser speak this line when a voice conversation starts:
# the same words every time, so the way to a person never depends on the model.
VOICE_OPENING_LINE = ("Hi, this is Bookly's AI assistant. You can ask for a person at any "
                      "time. How can I help?")

# Short fillers the voice page says, in turn, when a reply is taking a while. Fixed wording,
# chosen by code. Each is a neutral opening word that the reply can follow straight away.
# None promises a wait ("One moment"), an action ("Let me check") or a yes ("Sure").
# The dots draw out the first word; the comma keeps the voice from dropping as if the
# sentence had ended.
HOLDING_PHRASES = ("Okay... so,", "Alright... so,")

# Said instead when the agent has really started looking something up. These do claim an
# action, so the voice page may say one only after the server reports that one of
# LOOKUP_TOOLS is running in this turn. Never on a timer, and never for a handoff or an offer.
LOOKUP_PHRASES = ("Let me check that.", "Let me look that up.", "Checking that now.")
LOOKUP_TOOLS = ("lookup_order", "search_policy", "check_return_eligibility")

# Added to the prompt in a voice conversation only.
VOICE_NOTE = """This conversation is spoken: your reply is read aloud to the customer, and their \
messages are speech turned into text, so expect small mis-hearings. The customer has \
already heard this opening line: \"""" + VOICE_OPENING_LINE + """\" Do not greet them again and do not \
repeat it.
Keep every reply to one or two short sentences, and ask for one thing at a time. No lists.
To verify, ask for the order number, then for EITHER the billing ZIP code OR the last four \
digits of the card, said one digit at a time. Do not offer the email as an option: spoken \
email addresses can't be checked here. If the customer offers an email, ask for the ZIP \
code or the last four digits instead."""

HANDOFF_PROMPT = IDENTITY + """

This conversation has just been passed to a person on Bookly's team. Reason: {reason}
You have no tools now. Write one short closing message. Say that the conversation has been \
passed to a person along with a summary, so the customer won't have to repeat themselves. \
Do not promise when or how they will be contacted, do not ask another question, and do not \
share any order information that has not already been shared."""

# Added to the handoff prompt in a voice conversation only: the closing message is read
# aloud, so it gets a length limit. Prompt-driven and measured (scenario V3), not enforced.
VOICE_CLOSING_WORD_LIMIT = 50
VOICE_HANDOFF_NOTE = ("This conversation is spoken: your closing message is read aloud. Keep "
                      f"it under {VOICE_CLOSING_WORD_LIMIT} words.")

FALLBACK_REPLY = "Sorry, I couldn't complete that. Please try rephrasing your request."
ERROR_REPLY = "Sorry, something went wrong on our side. Please try again, or ask for a person."
NOTHING_TO_CONFIRM_REPLY = "There is nothing waiting for your confirmation, so nothing was refunded."
REFUND_FAILED_REPLY = (
    "Sorry, I couldn't complete the refund, so no money has moved. I can bring in a person "
    "from our team if you'd like."
)
# What the model is shown in place of a typed message when a button is pressed.
PERSON_BUTTON_TEXT = "(The customer pressed the Talk to a person button.)"
CONFIRM_BUTTON_TEXT = "(The customer pressed the Confirm button.)"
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
        prompt = HANDOFF_PROMPT.format(reason=created.payload["ticket"]["reason"])
        return prompt + "\n\n" + VOICE_HANDOFF_NOTE if is_voice(state) else prompt
    prompt = BASE_PROMPT + "\n\n" + PHASE_PROMPTS[phase(state)]
    if returns.offer_just_cancelled(state.events):
        prompt += "\n\n" + OFFER_CANCELLED_NOTE
    if is_voice(state):
        prompt += "\n\n" + VOICE_NOTE
    return prompt


def _block_to_dict(block) -> dict:
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": "text", "text": block.text}


def _run_confirmed_refund(offer: dict, events, new_events: list, via: str,
                          heard: dict = None) -> str:
    """The code-only step that issues a confirmed refund. Returns the words for the customer.

    Everything it uses comes from the recorded offer and the recorded verification: the
    order, the amount and the card. Nothing comes from the model.
    """
    # heard is the speech score of a spoken confirmation: written down, never a condition.
    new_events.append(
        Event("confirmation_received", {"via": via, "order": offer["order"], **(heard or {})}))
    customer = returns.verified_customer(events)
    outcome = payments.issue_refund(customer, offer["order"], offer["amount_cents"])
    if not outcome["ok"]:
        new_events.append(
            Event("refund_failed", {"order": offer["order"], "reason": outcome["reason"]}))
        return REFUND_FAILED_REPLY
    new_events.append(Event("refund_issued", {**offer, "refund_id": outcome["refund_id"]}))
    return returns.receipt(offer)


def handle_turn(state: State, user_text: str, client=None, button: str = None,
                spoken: dict = None, on_tool=None) -> TurnResult:
    """Take the state plus one customer message; return the reply, the events, the new state.

    button is None for a typed message, "person" for the "Talk to a person" button, or
    "confirm" for the "Confirm" button. A press is recorded as its own event, not as words
    the customer said.

    spoken is None for a typed message. For a spoken one it is {"confidence": a number or
    None}: the browser's score for how sure it was of the words. Code records the score and
    never acts on it; a spoken message goes through exactly the same rules as a typed one.

    on_tool, if given, is called with a tool's name just before code runs it. It is a notice
    only (the voice page uses it to say "Let me check that" while a lookup runs); it cannot
    change what the turn does.
    """
    heard = None
    if spoken is not None:
        heard = {"confidence": spoken.get("confidence")}
        if "heard_ms" in spoken:
            heard["heard_ms"] = spoken["heard_ms"]  # timing only, recorded for the log
    voice = is_voice(state)  # started on the voice page; decided by a recorded event
    if button == "person":
        user_text = PERSON_BUTTON_TEXT
        new_events = [Event("person_button_pressed", {})]
    elif button == "confirm":
        user_text = CONFIRM_BUTTON_TEXT
        new_events = [Event("confirm_button_pressed", {})]
    else:
        said = {"spoken": True, **heard} if heard else {}
        new_events = [Event("customer_message", {"text": user_text, **said})]
    messages = list(state.messages) + [{"role": "user", "content": user_text}]

    def current() -> State:
        return State(messages=tuple(messages), events=state.events + tuple(new_events))

    def code_reply(reply: str) -> TurnResult:
        """End the turn with words written by code. The model is not called."""
        messages.append({"role": "assistant", "content": reply})
        return TurnResult(reply=reply, events=new_events, state=current())

    if phase(state) == "closed":
        # Already with a person: a fixed line, and the model is not called.
        new_events.append(Event("closed_reply", {}))
        return code_reply(CLOSED_REPLY)

    # Confirmation. An offer is open only if the last thing that happened was the offer.
    offer = returns.pending_offer(state.events)
    typed_confirmation = button is None and returns.is_exact_confirmation(user_text)
    if offer and (button == "confirm" or typed_confirmation):
        via = "button" if button == "confirm" else ("spoken" if heard else "typed")
        return code_reply(_run_confirmed_refund(
            offer, state.events, new_events, via, heard if via == "spoken" else None))
    if button == "confirm":
        # A stale or repeated press: there is no offer, so nothing runs.
        new_events.append(Event("confirm_without_offer", {}))
        return code_reply(NOTHING_TO_CONFIRM_REPLY)
    if offer:
        # Anything other than a confirmation takes the offer off the table. The message is
        # then handled like any other; the model can propose again for a fresh offer.
        new_events.append(Event("offer_cancelled", {"order": offer["order"]}))

    client = client or make_client()
    turn_started = time.time()
    model = config.VOICE_MODEL if voice else config.MODEL

    def length(text: str) -> dict:
        """In a voice conversation, record how many words were spoken: length is time."""
        return {"words": len(text.split())} if voice else {}

    if button == "person" or handoff.is_plain_request_for_person(user_text):
        # Way out: code hears a plain request for a person (typed, or the button) and hands
        # off before the model runs.
        new_events.append(handoff.handoff_event(
            current().events,
            trigger="customer_asked",
            reason=("The customer pressed the Talk to a person button." if button == "person"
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
            "model": model,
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
                        "model": model,
                        "ms": call_ms,
                        "turn_ms": round((time.time() - turn_started) * 1000),
                        **length(reply),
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
                if on_tool is not None:
                    on_tool(tool_use.name)
                result, tool_events = run_tool(tool_use.name, tool_use.input, current())
                new_events.extend(tool_events)
            results.append(
                {"type": "tool_result", "tool_use_id": tool_use.id, "content": json.dumps(result)}
            )
        messages.append({"role": "user", "content": results})

        if phase(current()) == "awaiting_confirmation":
            # propose_return recorded an offer. Code words it, so the amount, the books and
            # the card in front of the customer are exactly what a confirmation will run.
            reply = returns.read_back(returns.pending_offer(current().events), spoken=voice)
            new_events.append(Event(
                "read_back",
                {"text": reply, "turn_ms": round((time.time() - turn_started) * 1000),
                 **length(reply)}))
            messages.append({"role": "assistant", "content": reply})
            break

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
