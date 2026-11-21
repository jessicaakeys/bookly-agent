"""The event record: one plain entry per thing that happened.

Later rungs add more event types (tool calls, refusals, handoffs). The customer
panel and the team trace will both read this same list.
"""
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    type: str  # e.g. "customer_message", "model_reply"
    payload: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
