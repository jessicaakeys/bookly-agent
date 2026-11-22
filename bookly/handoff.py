"""Handoff: passing the conversation to a person, with a summary ticket. Pure code.

Two jobs:
1. Spot a plain request for a person in the customer's own words, so code can hand off
   at once without asking the model.
2. Build the ticket from the recorded events: who, what they want, what is verified, and
   what the agent did.
"""
import re

from bookly.events import Event

PERSON_WORDS = {"person", "human", "agent", "representative", "operator"}
ASKING_WORDS = ("talk", "speak", "chat", "connect", "transfer", "get", "need", "want", "give")
# Small words that may sit between the asking word and the person word, or around a bare one.
FILLER_WORDS = {
    "a", "an", "the", "to", "with", "me", "my", "real", "live", "actual", "please", "now",
    "one", "of", "your", "through", "i", "i'd", "like", "just", "can", "could", "you", "would",
    "let", "put", "some",
}
# With a "not" in the message, code cannot tell what is wanted, so the model handles it.
NEGATION_WORDS = {"not", "don't", "dont", "never", "without", "didn't", "won't", "can't", "cannot"}


def _is_person_word(word: str) -> bool:
    return word in PERSON_WORDS or (word.endswith("s") and word[:-1] in PERSON_WORDS)


def _is_asking_word(word: str) -> bool:
    return word.startswith(ASKING_WORDS)


def is_plain_request_for_person(text: str) -> bool:
    """True only for an unmistakable request, e.g. 'I want to talk to a person' or 'agent please'.

    'Are you a human?' and 'Where is my copy of The Secret Agent?' are False: those go to
    the model, which can answer, or ask whether the customer wants a person.
    """
    words = re.findall(r"[a-z']+", text.lower())
    if not any(_is_person_word(w) for w in words) or any(w in NEGATION_WORDS for w in words):
        return False
    # Case 1: the message is little more than the word itself ("human please", "a real person").
    if all(_is_person_word(w) or w in FILLER_WORDS for w in words):
        return True
    # Case 2: an asking word, then only small words, then a person word ("speak with an agent").
    for i, word in enumerate(words):
        if not _is_asking_word(word):
            continue
        for following in words[i + 1:]:
            if _is_person_word(following):
                return True
            if following not in FILLER_WORDS and not _is_asking_word(following):
                break
    return False


def _agent_did(events) -> list:
    """Plain lines describing what the agent did, taken from the event record."""
    lines = []
    for event in events:
        p = event.payload
        if event.type == "verification_succeeded":
            lines.append(f"Verified the customer using order {p['order']}")
        elif event.type == "verification_failed":
            lines.append(f"Verification attempt {p['attempt']} failed")
        elif event.type == "policy_found":
            lines.append(f"Looked up policy: {', '.join(p['sections'])}")
        elif event.type == "policy_no_match":
            lines.append(f"Searched policy for \"{p['query']}\" and found nothing")
        elif event.type == "return_eligibility_checked" and p["order"]:
            verdict = "eligible" if p["eligible"] else f"not eligible ({p['reason']})"
            lines.append(f"Checked a return on order {p['order']}: {verdict}")
        elif event.type == "return_proposed":
            lines.append(f"Offered a refund of ${p['amount_cents'] / 100:.2f} on order {p['order']}")
        elif event.type == "offer_cancelled":
            lines.append("The refund offer was cancelled (the customer did not confirm)")
        elif event.type == "refund_issued":
            lines.append(f"Issued a refund of ${p['amount_cents'] / 100:.2f} on order "
                         f"{p['order']} ({', '.join(p['items'])}) to the {p['destination']}; "
                         "no return required")
        elif event.type == "refund_failed":
            lines.append(f"A confirmed refund on order {p['order']} could not be issued ({p['reason']})")
    return lines or ["Nothing yet"]


def build_ticket(events, reason: str, want: str, next_step: str) -> dict:
    """The summary a person receives. 'customer' and 'verified' come only from recorded events."""
    verified = [e for e in events if e.type == "verification_succeeded"]
    said = [e.payload["text"] for e in events if e.type == "customer_message"]
    return {
        "customer": verified[0].payload["customer"] if verified else "Not verified",
        "verified": bool(verified),
        "verified_with_order": verified[0].payload["order"] if verified else None,
        "wants": want,
        "reason": reason,
        "suggested_next_step": next_step,
        "agent_did": _agent_did(events),
        "customer_said": said[-3:],  # the customer's last three messages, word for word
    }


def handoff_event(events, trigger: str, reason: str, want: str, next_step: str) -> Event:
    """trigger is one of: customer_asked, model_escalated, verification_locked, refund_over_limit."""
    ticket = build_ticket(events, reason, want, next_step)
    return Event("handoff_created", {"trigger": trigger, "ticket": ticket})


def format_ticket(ticket: dict) -> str:
    """The ticket as plain text, for the terminal (the team view arrives in a later rung)."""
    lines = ["--- Ticket for the Bookly team ---"]
    lines.append(f"Customer: {ticket['customer']}")
    if ticket["verified"]:
        lines.append(f"Verified: yes, with order {ticket['verified_with_order']}")
    else:
        lines.append("Verified: no")
    lines.append(f"Wants: {ticket['wants']}")
    lines.append(f"Reason for handoff: {ticket['reason']}")
    lines.append(f"Suggested next step: {ticket['suggested_next_step']}")
    lines.append("Agent did: " + "; ".join(ticket["agent_did"]))
    lines.append("Customer said: " + " | ".join(ticket["customer_said"]))
    return "\n".join(lines)
