"""Web wrapper: a small server for the chat page. Run: python -m bookly.web

Then open http://127.0.0.1:8000 in a browser. The server answers four kinds of request:
  GET  /            send the chat page
  POST /api/turn    take one typed customer message, call handle_turn, send back the reply
  POST /api/person  the "Talk to a person" button; same path, with no typed message
  POST /api/confirm the "Confirm" button under a refund offer; same path again

Each conversation's state is kept here on the server, in memory. The browser holds only a
random conversation id. "Verified" is worked out from the recorded events, so the events
must never be somewhere a customer could edit them. Restarting the server forgets every
conversation.
"""
import secrets
import threading

from flask import Flask, jsonify, request

from bookly import config
from bookly.agent import handle_turn
from bookly.handoff import format_ticket
from bookly.state import State, phase

HOST = "127.0.0.1"  # this machine only; nothing else on the network can reach it
PORT = 8000

app = Flask(__name__)  # serves files in bookly/static/ under /static/
conversations = {}  # conversation id -> State
one_turn_at_a_time = threading.Lock()  # a double click must not run two turns on one state
client = None  # None means handle_turn makes the real API client; tests put a fake here


@app.get("/")
def page():
    return app.send_static_file("index.html")


@app.post("/api/turn")
def turn():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()
    if not text:
        return jsonify(error="Please type a message."), 400
    return _run_turn(data.get("conversation_id"), text, button=None)


@app.post("/api/person")
def person():
    data = request.get_json(silent=True) or {}
    return _run_turn(data.get("conversation_id"), "", button="person")


@app.post("/api/confirm")
def confirm():
    data = request.get_json(silent=True) or {}
    return _run_turn(data.get("conversation_id"), "", button="confirm")


def _run_turn(conversation_id, text, button):
    with one_turn_at_a_time:
        if conversation_id is None:
            # The first message of a conversation: the server makes up the id.
            conversation_id = secrets.token_urlsafe(16)
            conversations[conversation_id] = State()
        elif conversation_id not in conversations:
            # An id the server does not know, for example after a restart.
            return jsonify(error="This conversation has expired. Please start a new one."), 404

        result = handle_turn(conversations[conversation_id], text, client=client, button=button)
        conversations[conversation_id] = result.state

        for event in result.events:
            if event.type == "handoff_created":
                # What the team would receive. It is printed here in the server's terminal
                # and is never sent to the customer's page.
                print("\n" + format_ticket(event.payload["ticket"]) + "\n", flush=True)

        # The customer's page gets the reply, whether the chat is closed, and whether to show
        # the Confirm button. Nothing else.
        return jsonify(
            conversation_id=conversation_id,
            reply=result.reply,
            closed=phase(result.state) == "closed",
            awaiting_confirmation=phase(result.state) == "awaiting_confirmation",
        )


def main() -> None:
    config.get_api_key()  # stop now, with a clear message, if the key is missing
    print(f"Bookly web chat: open http://{HOST}:{PORT} (Ctrl+C to stop)")
    app.run(host=HOST, port=PORT)


if __name__ == "__main__":
    main()
