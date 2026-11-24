"""Returns: the eligibility rule, the pending offer, and the fixed wording. Pure code.

The model proposes a return. Everything here is decided by code from the mock data:
whether the return is allowed, the exact amount, the card it goes to, and the words of
the offer and the receipt.
"""
import re
from datetime import date, timedelta

from bookly import config, payments
from bookly.order_system import find_order
from bookly.verification import normalize_order_id

CONFIRM_WORDS = {"yes", "confirm", "go ahead"}


def money(cents: int) -> str:
    return f"${cents / 100:.2f}"


def _titles(titles: list) -> str:
    """['A'] -> 'A';  ['A', 'B'] -> 'A and B';  ['A', 'B', 'C'] -> 'A, B and C'."""
    return titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]


def verified_customer(events):
    """The customer record behind the recorded verification, or None if not verified."""
    verified = [e for e in events if e.type == "verification_succeeded"]
    if not verified:
        return None
    customer, _order = find_order(verified[0].payload["order"])
    return customer


def _no(reason: str, message: str, **extra) -> dict:
    return {"eligible": False, "reason": reason, "message": message, **extra}


def eligibility(customer: dict, order_text: str, item_titles) -> dict:
    """Decide whether these books from this order can be refunded, and for how much.

    The checks run in this order; the first one that fails is the answer.
    """
    order_id = normalize_order_id(str(order_text))
    order = next((o for o in customer["orders"] if o["id"] == order_id), None)
    if order is None:
        # Also the answer for another customer's order: it is not on this account.
        return _no("order_not_found", "That order is not on this customer's account.")

    wanted = {str(t).strip().lower() for t in (item_titles if isinstance(item_titles, list) else [])}
    items = [item for item in order["items"] if item["title"].lower() in wanted]
    in_order = [item["title"] for item in order["items"]]
    if not wanted or len(items) != len(wanted):
        return _no("item_not_found",
                   f"Use exact titles. The books in order {order_id} are: {_titles(in_order)}.")
    titles = [item["title"] for item in items]
    found = {"order": order_id, "items": titles}

    if order["status"] != "delivered":
        return _no("not_delivered", "This order has not been delivered yet, so it can't be "
                   "returned yet.", **found)

    blocked = [i["title"] for i in items if i["format"] in config.NON_RETURNABLE_FORMATS]
    if blocked:
        return _no("non_returnable", f"{_titles(blocked)} is an e-book or gift card, and those "
                   "cannot be returned.", **found)

    last_day = date.fromisoformat(order["delivered"]) + timedelta(days=config.RETURN_WINDOW_DAYS)
    if date.fromisoformat(config.MOCK_TODAY) > last_day:
        return _no("past_window", f"This order was delivered on {order['delivered']}. The "
                   f"{config.RETURN_WINDOW_DAYS}-day return window ended on {last_day}.", **found)

    if payments.order_already_refunded(order_id):
        return _no("already_refunded", "A refund has already been issued on this order. Only "
                   "one refund per order can be made here.", **found)

    amount_cents = sum(payments.to_cents(item["price"]) for item in items)
    found["amount_cents"] = amount_cents
    if payments.refunded_total_cents(customer) + amount_cents > config.REFUND_LIMIT_CENTS:
        return _no("over_limit", "This refund needs approval from a person.", **found)

    return {"eligible": True, **found,
            "destination": f"card ending {customer['card_last4']}"}


def pending_offer(events):
    """The refund offer waiting for the customer's confirmation, or None.

    An offer is open from the moment code records it until the very next thing happens:
    a refund, a failed refund, or a cancellation.
    """
    offer = None
    for event in events:
        if event.type == "return_proposed":
            offer = event.payload
        elif event.type in ("refund_issued", "refund_failed", "offer_cancelled"):
            offer = None
    return offer


def offer_just_cancelled(events) -> bool:
    """True if the customer's latest message cancelled an open offer (this turn)."""
    for event in reversed(events):
        if event.type == "offer_cancelled":
            return True
        if event.type in ("customer_message", "person_button_pressed", "confirm_button_pressed"):
            return False
    return False


def is_exact_confirmation(text: str) -> bool:
    """True only when the whole message is 'yes', 'confirm' or 'go ahead'.

    'Yes, but wait' and 'yeah sure' are False: the offer is repeated, never guessed at.
    """
    words = re.findall(r"[a-z]+", text.lower())
    return " ".join(words) in CONFIRM_WORDS


def _book_or_books(offer: dict) -> str:
    return "book" if len(offer["items"]) == 1 else "books"


def read_back(offer: dict, spoken: bool = False) -> str:
    """The offer the customer sees. Fixed wording; the amount and card come from code.

    In a voice conversation only the last sentence differs: it asks for the word "confirm",
    which the speech test heard most reliably.
    """
    how = "Say confirm" if spoken else "Press Confirm or reply yes"
    return (f"I can refund {money(offer['amount_cents'])} for {_titles(offer['items'])} from "
            f"order {offer['order']} to your {offer['destination']}. {how} to go ahead, or "
            "tell me what to change.")


# How every receipt begins. A full sentence, because in a voice conversation it is read
# aloud. The prompt and the scripted checks recognise the receipt by these words.
RECEIPT_OPENING = "I've issued a refund of"


def receipt(offer: dict) -> str:
    """What the customer sees once the refund has been issued. Fixed wording.

    This is the only place a customer is told a book need not be sent back, and only after
    the money has moved. "For this refund" is deliberate: it makes no promise about the next.
    """
    return (f"{RECEIPT_OPENING} {money(offer['amount_cents'])} to your {offer['destination']} "
            f"for {_titles(offer['items'])}, from order {offer['order']}. For this refund, you "
            f"don't need to send the {_book_or_books(offer)} back. Is there anything else I "
            "can help with?")
