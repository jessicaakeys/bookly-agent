"""Command Line Interface (Terminal wrapper): read a line, call handle_turn, print the reply. Run: python -m bookly.cli"""
from bookly.agent import handle_turn, make_client
from bookly.state import State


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


if __name__ == "__main__":
    main()
