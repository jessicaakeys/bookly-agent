"""Loads the mock customers and orders. In production this would call Bookly's order system.

The model never reads this directly. Code reads it when a tool runs.
"""
import json
from pathlib import Path

DATA_FILE = Path(__file__).parent / "data" / "orders.json"


def load_customers() -> list:
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)["customers"]


def find_order(order_id: str):
    """Return (customer, order) for an exact order id like 'BK1042', or None."""
    for customer in load_customers():
        for order in customer["orders"]:
            if order["id"] == order_id:
                return customer, order
    return None


def account_summary(customer: dict) -> dict:
    """What the model is given about a verified customer: titles, statuses and dates only.

    Deliberately leaves out the customer's name, prices, email, ZIP and card digits. The
    model cannot say what it was never given, so it uses a name only if the customer
    shares one. (The name is still recorded by code for the handoff ticket.)
    """
    return {
        "orders": [
            {
                "order": order["id"],
                "status": order["status"],
                "placed": order["placed"],
                "delivered": order["delivered"],
                "titles": [item["title"] for item in order["items"]],
            }
            for order in customer["orders"]
        ],
    }
