"""Rung 1 smoke test. Run from the repo root: python -m scripts.smoke

Part 1 checks the mock data (no API call). Part 2 runs a two-turn conversation
(one real API call per turn) to prove the agent remembers turn 1 in turn 2.
"""
from bookly.agent import handle_turn, make_client
from bookly.order_system import load_customers
from bookly.state import State


def check_data() -> None:
    customers = load_customers()
    ids = [o["id"] for c in customers for o in c["orders"]]
    assert len(ids) == len(set(ids)), "duplicate order ids"
    for c in customers:
        for key in ("name", "email", "billing_zip", "card_last4", "refunded_total", "orders"):
            assert key in c, f"{c.get('name')} missing {key}"
    print(f"data ok: {len(customers)} customers, {len(ids)} orders")


def check_multi_turn() -> None:
    client = make_client()
    state = State()
    r1 = handle_turn(state, "Hi, my name is Maya and I have a question about a book.", client=client)
    print("Turn 1 reply:", r1.reply)
    r2 = handle_turn(r1.state, "What name did I just give you?", client=client)
    print("Turn 2 reply:", r2.reply)
    assert "maya" in r2.reply.lower(), "agent did not remember turn 1"
    kinds = [e.type for e in r1.events + r2.events]
    assert kinds == ["customer_message", "model_reply"] * 2, kinds
    print("multi-turn ok; events:", kinds)
    print("timing ms:", [e.payload["ms"] for e in r1.events + r2.events if e.type == "model_reply"])


if __name__ == "__main__":
    check_data()
    check_multi_turn()
