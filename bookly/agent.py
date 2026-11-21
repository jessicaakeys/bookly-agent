"""The single entry point: handle one customer turn.

Terminal, web and voice are all thin wrappers around handle_turn. Later rungs add
tools, verification and handoff rules inside this function; its shape stays the same.
"""
import time
from dataclasses import dataclass, field

import anthropic

from bookly import config
from bookly.events import Event

# Rung 1 prompt: no tools yet, so the agent must not pretend it can look anything up.
SYSTEM_PROMPT = """You are Bookly's customer support assistant for an online bookstore.
Be brief, friendly and plain-spoken.
You cannot look up orders or take any action yet. Never invent order details, \
policies, or claim that you did something. If asked for something you cannot do, \
say so and offer to connect the customer with a person."""


@dataclass(frozen=True)
class State:
    """Everything the agent knows between turns. Later rungs add facts such as 'verified'."""
    messages: tuple = ()  # the conversation so far, in the API's message format


@dataclass(frozen=True)
class TurnResult:
    reply: str
    events: list = field(default_factory=list)
    state: State = field(default_factory=State)


def make_client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=config.get_api_key())


def handle_turn(state: State, user_text: str, client=None) -> TurnResult:
    """Take the state plus one customer message; return the reply, the events, the new state."""
    client = client or make_client()
    events = [Event("customer_message", {"text": user_text})]

    messages = list(state.messages) + [{"role": "user", "content": user_text}]

    started = time.time()
    response = client.messages.create(
        model=config.MODEL,
        max_tokens=config.MAX_TOKENS,
        system=SYSTEM_PROMPT,
        messages=messages,
    )
    elapsed_ms = round((time.time() - started) * 1000)

    reply = "".join(block.text for block in response.content if block.type == "text")
    events.append(Event("model_reply", {"text": reply, "model": config.MODEL, "ms": elapsed_ms}))

    messages.append({"role": "assistant", "content": reply})
    return TurnResult(reply=reply, events=events, state=State(messages=tuple(messages)))
