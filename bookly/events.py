"""The event record: one plain entry per thing that happened.

The customer panel (bookly/panel.py) and the test log (bookly/uat_log.py) both read this
same list: the panel shows a chosen few lines, the log shows everything.

Event types so far:
  customer_message, model_reply          every turn (model_reply carries timing in ms)
  person_button_pressed                  the customer pressed "Talk to a person" (takes the
                                         place of customer_message for that turn)
  tool_call                              the model proposed a tool call
  tool_refused                           code refused it (not on the current menu, or a lookup
                                         after verification was locked)
  verification_succeeded / _failed       recorded by code; "verified" is derived from these
  policy_found / policy_no_match         recorded by code when search_policy runs
  return_eligibility_checked             code ran the return rules (eligible or not, and why)
  return_proposed                        code recorded a refund offer: order, books, amount, card,
                                         and return_required (false: the customer keeps the book)
  read_back                              code showed the customer the exact offer
  confirm_button_pressed                 the customer pressed "Confirm" (in place of
                                         customer_message for that turn)
  confirmation_received                  code heard a confirmation right after an offer
  refund_issued / refund_failed          code issued the refund (carries the offer, including
                                         return_required), or the payment system refused
  offer_cancelled                        the customer said something else, so the offer is off
  confirm_without_offer                  "Confirm" was pressed with no offer open; nothing ran
  handoff_created                        passed to a person; carries the ticket and the trigger
                                         (customer_asked, model_escalated, verification_locked,
                                         refund_over_limit)
  conversation_closed                    the closing message was sent; "closed" is derived from it
  closed_reply                           a message arrived after closing; fixed line, no model call
  step_limit_or_empty                    the turn ended without a reply from the model
  model_error                            the model could not be reached; code sent a fixed reply

Voice (rung 8). A spoken customer_message also carries spoken: true and the browser's
confidence score; a spoken confirmation_received carries via: "spoken" and the score. The
score is recorded and never used to decide anything.
  voice_started                          a conversation began on the voice page; carries the
                                         fixed opening line that code had the browser speak
  reply_interrupted                      the customer cut off a spoken reply (browser-reported)
  no_speech                              the microphone was opened but nothing was heard
  mic_blocked                            the browser was refused the microphone
  holding_phrase                         the page said a fixed holding or lookup phrase while waiting
  reply_started                          timing only: how long after a reply arrived the customer
                                         began to hear it (a spoken customer_message also carries
                                         heard_ms: Chrome's wait before handing over the words)
  speech_generated                       the optional speech service made audio of a reply
                                         (carries the voice, the wait for the first audio, the length)
  speech_fallback                        the speech service failed; the browser's voice was used
"""
import time
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Event:
    type: str  # e.g. "customer_message", "model_reply"
    payload: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
