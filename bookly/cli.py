"""Command Line Interface (Terminal wrapper): read a line, call handle_turn, print the reply. Run: python -m bookly.cli"""
from bookly.agent import handle_turn, make_client
from bookly.handoff import format_ticket
from bookly.state import State, phase


def main() -> None:
    client = make_client()
    state = State()
    print("Bookly support (type 'quit' to exit)")
    while True:
        text = input("\nYou: ").strip()
        if text.lower() in {"quit", "exit"}:
            break
        if not text:
            continue
        result = handle_turn(state, text, client=client)
        state = result.state
        print(f"\nBookly: {result.reply}")
        for event in result.events:
            if event.type == "handoff_created":
                # What the team would receive. The customer would not see this.
                print("\n" + format_ticket(event.payload["ticket"]))
        if phase(state) == "closed":
            break


if __name__ == "__main__":
    main()
