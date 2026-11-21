"""The event record: one plain entry per thing that happened.

The customer panel and the team trace will both read this same list.

Event types so far:
  customer_message, model_reply          every turn (model_reply carries timing in ms)
  tool_call                              the model proposed a tool call
  tool_refused                           code refused it (not on the current menu)
  verification_succeeded / _failed       recorded by code; "verified" is derived from these
  step_limit_or_empty                    the turn ended without a reply from the model
Later rungs add more (handoffs, confirmations, refunds).
"""
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    type: str  # e.g. "customer_message", "model_reply"
    payload: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
