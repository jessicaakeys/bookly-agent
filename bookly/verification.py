"""Verification: clean up what the customer said, then check it. Pure code; no model, no API.

A customer is verified when they give an order number plus one detail (email, last four
of the card, or billing ZIP) that belongs to the same customer as that order.
"""
import re

from bookly.order_system import find_order

_DIGIT_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4",
    "five": "5", "six": "6", "seven": "7", "eight": "8", "nine": "9",
}
_DIGIT_WORD_PATTERN = re.compile(r"\b(" + "|".join(_DIGIT_WORDS) + r")\b")


def words_to_digits(text: str) -> str:
    """'BK one zero four two' -> 'bk 1 0 4 2' (speech often returns number words)."""
    return _DIGIT_WORD_PATTERN.sub(lambda m: _DIGIT_WORDS[m.group(1)], text.lower())


def normalize_order_id(text: str) -> str:
    """'BK 1 zero four two', 'bk-1042' and 'BK1042' all become 'BK1042'."""
    return re.sub(r"[^a-z0-9]", "", words_to_digits(text)).upper()


def detail_matches(customer: dict, detail: str) -> bool:
    """True if the detail is this customer's email, billing ZIP, or last four of the card.

    Spoken emails ('maya dot chen at ...') are not handled; voice should steer to ZIP or
    last four.
    """
    detail = detail.strip()
    if "@" in detail:
        return re.sub(r"\s+", "", detail).lower() == customer["email"].lower()
    digits = re.sub(r"\D", "", words_to_digits(detail))
    return digits != "" and digits in (customer["billing_zip"], customer["card_last4"])


def verify(order_text: str, detail_text: str):
    """Return (customer, order_id) if the pair checks out, otherwise None.

    A wrong order number and a wrong detail look the same to the caller on purpose, so
    the agent cannot be used to find out which order numbers exist.
    """
    order_id = normalize_order_id(order_text)
    found = find_order(order_id)
    if found is None:
        return None
    customer, _order = found
    if not detail_matches(customer, detail_text):
        return None
    return customer, order_id
