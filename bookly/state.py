"""State, and the rules derived from it.

The agent's phase (unverified, verified, awaiting confirmation, handoff, closed) is worked
out from the recorded events. The model's own words never change it.
"""
from dataclasses import dataclass

from bookly.returns import pending_offer


@dataclass(frozen=True)
class State:
    """Everything the agent knows between turns."""
    messages: tuple = ()  # the conversation so far, in the API's message format
    events: tuple = ()  # every event recorded so far, oldest first


def count_events(state: State, event_type: str) -> int:
    return sum(1 for e in state.events if e.type == event_type)


def failed_attempts(state: State) -> int:
    return count_events(state, "verification_failed")


def is_voice(state: State) -> bool:
    """True if this conversation was started on the voice page (a recorded fact)."""
    return count_events(state, "voice_started") > 0


def phase(state: State) -> str:
    if count_events(state, "conversation_closed") > 0:
        return "closed"  # the closing message has been sent; nothing more happens
    if count_events(state, "handoff_created") > 0:
        return "handoff"  # passed to a person; the model writes one closing message
    if pending_offer(state.events) is not None:
        return "awaiting_confirmation"  # a refund offer is waiting for the customer's yes
    if count_events(state, "verification_succeeded") > 0:
        return "verified"
    return "unverified"


# The tool menu per phase. There is no refund tool on any menu: only code issues refunds.
TOOLS_BY_PHASE = {
    "unverified": ["search_policy", "lookup_order", "escalate_to_human"],
    "verified": ["search_policy", "check_return_eligibility", "propose_return",
                 "escalate_to_human"],
    "awaiting_confirmation": [],
    "handoff": [],
    "closed": [],
}


def allowed_tools(state: State) -> list:
    return TOOLS_BY_PHASE[phase(state)]
