"""The mock payment system. In production this would call Bookly's payment provider.

issue_refund is the only function in the project that moves money. It is called from one
place (the confirm path in agent.py), and it is not a tool, so the model cannot reach it.

Refunds are kept in memory, so they are forgotten when the program restarts. Production
would read the payment provider's own records over a time window.
"""
from bookly import config

_refunds = {}  # order id -> {"customer": email, "amount_cents": int}


def reset() -> None:
    """Forget every refund issued in this run. Used by the tests so they repeat exactly."""
    _refunds.clear()


def to_cents(dollars: float) -> int:
    """Money is counted in whole cents, so sums are exact (no 0.1 + 0.2 surprises)."""
    return round(dollars * 100)


def refunded_total_cents(customer: dict) -> int:
    """Everything refunded to this customer: the seeded starting total plus this run's."""
    this_run = sum(r["amount_cents"] for r in _refunds.values() if r["customer"] == customer["email"])
    return to_cents(customer["refunded_total"]) + this_run


def order_already_refunded(order_id: str) -> bool:
    return order_id in _refunds


def issue_refund(customer: dict, order_id: str, amount_cents: int) -> dict:
    """Move the money (pretend). Refuses a second refund on an order and anything over the limit.

    These two checks repeat what the eligibility rule already checked. They are here as
    well so that no caller, now or later, can get past them.
    """
    if order_already_refunded(order_id):
        return {"ok": False, "reason": "already_refunded"}
    if refunded_total_cents(customer) + amount_cents > config.REFUND_LIMIT_CENTS:
        return {"ok": False, "reason": "over_limit"}
    _refunds[order_id] = {"customer": customer["email"], "amount_cents": amount_cents}
    return {"ok": True, "refund_id": f"RF-{order_id}"}
