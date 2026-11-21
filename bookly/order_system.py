"""Loads the mock customers and orders. In production this would call Bookly's order system.

Nothing in rung 1 reads this for the model; the lookup tool starts using it in rung 2.
"""
import json
from pathlib import Path

DATA_FILE = Path(__file__).parent / "data" / "orders.json"


def load_customers() -> list:
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)["customers"]
