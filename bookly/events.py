"""The event record: one plain entry per thing that happened.

The customer panel and the team trace will both read this same list.

Event types so far:
  customer_message, model_reply          every turn (model_reply carries timing in ms)
  person_button_pressed                  the customer pressed "Talk to a person" (takes the
                                         place of customer_message for that turn)
  tool_call                              the model proposed a tool call
  tool_refused                           code refused it (not on the current menu)
  verification_succeeded / _failed       recorded by code; "verified" is derived from these
  policy_found / policy_no_match         recorded by code when search_policy runs
  handoff_created                        passed to a person; carries the ticket and the trigger
                                         (customer_asked, model_escalated, verification_locked)
  conversation_closed                    the closing message was sent; "closed" is derived from it
  closed_reply                           a message arrived after closing; fixed line, no model call
  step_limit_or_empty                    the turn ended without a reply from the model
  model_error                            the model could not be reached; code sent a fixed reply
Later rungs add more (confirmations, refunds).
"""
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    type: str  # e.g. "customer_message", "model_reply"
    payload: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
