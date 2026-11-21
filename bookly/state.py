"""State, and the rules derived from it.

The agent's phase (unverified, verified, locked) is worked out from the recorded events.
The model's own words never change it.
"""
from dataclasses import dataclass

from bookly import config


@dataclass(frozen=True)
class State:
    """Everything the agent knows between turns."""
    messages: tuple = ()  # the conversation so far, in the API's message format
    events: tuple = ()  # every event recorded so far, oldest first


def count_events(state: State, event_type: str) -> int:
    return sum(1 for e in state.events if e.type == event_type)


def failed_attempts(state: State) -> int:
    return count_events(state, "verification_failed")


def phase(state: State) -> str:
    if count_events(state, "verification_succeeded") > 0:
        return "verified"
    if failed_attempts(state) >= config.VERIFICATION_FAILURE_LIMIT:
        return "verification_locked"  # rung 4 turns this into a handoff
    return "unverified"


# The tool menu per phase. Tools for later rungs are added to these lists as they are built.
TOOLS_BY_PHASE = {
    "unverified": ["lookup_order"],
    "verified": [],
    "verification_locked": [],
}


def allowed_tools(state: State) -> list:
    return TOOLS_BY_PHASE[phase(state)]
