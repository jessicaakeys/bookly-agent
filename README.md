# Bookly support agent

A customer support agent for a fictional online bookstore, Bookly. It answers order-status
questions, handles returns and refunds, answers policy questions from a small knowledge
file, and passes the conversation to a person when it should. It works in typed chat and in
voice, through the same code.

It is written in Python and calls the Anthropic API directly (tool use). There is no agent
framework: the loop that runs each turn is in `bookly/agent.py`.

Everything about Bookly is made up: the customers, orders, prices and policies.

## The idea

The model proposes; code decides, enforces the limits, runs the tools and records what
happened.

- **The model can never move money.** It can only propose a return. Code checks the rules,
  works out the amount, words the offer, and issues the refund only after the customer
  confirms that exact offer. The function that issues a refund is not a tool.
- **State comes from recorded facts, not from what the model says.** Whether a customer is
  verified, whether an offer is open and whether the conversation has been handed off are
  all worked out from a list of events that code records. The tools the model is offered
  depend on that state.
- **A person is always reachable.** A plain request for a person, or the on-screen button,
  is handled by code before the model runs. The person receives a summary ticket built from
  the recorded events.
- **The customer can see what was done.** A side panel lists the steps taken for them. Code
  writes every line of it from the same event record; the model writes none of it.

## Run it

You need Python 3.10 or newer (built and tested on 3.12) and an Anthropic API key.

```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Open `.env` and put your key in place of `your-key-here`. Then start the server:

```
python -m bookly.web
```

- Voice and chat inside a mock shop page: http://127.0.0.1:8000/voice (desktop Chrome). Click
  the chat button in the corner. You can hold the button to talk, or type.
- Plain typed chat: http://127.0.0.1:8000
- Terminal chat, with no server: `python -m bookly.cli`

The `DEEPGRAM_API_KEY` line in `.env` is optional. With it, replies are spoken in a more
natural voice. Without it, the voice page uses the browser's own voice.

Each conversation's full event record, including the handoff ticket, is written to a file
in `logs/`.

## Things to try

To be verified, give an order number plus one of: the email on the order, the last four
digits of the card, or the billing ZIP code.

| Customer | Order | ZIP | Card | What it shows |
|---|---|---|---|---|
| Maya Chen | BK1042 (two paperbacks, delivered) | 94110 | 4821 | "I want to return a book" gets a question about which one, then an offer, a confirmation and a refund |
| Maya Chen | BK1055 (in transit) | 94110 | 4821 | Order status; not returnable yet |
| Daniel Okafor | BK2001 (delivered in September) | 10027 | 1093 | Past the 30-day return window |
| Daniel Okafor | BK2002 (e-book) | 10027 | 1093 | E-books cannot be returned |
| Priya Raman | BK3001 ($32.00) | 60614 | 7735 | Already refunded $40.00, so this goes over the $50 limit and is passed to a person |

Other things worth trying:

- Ask a policy question, such as "what is your return policy?", before giving any details.
- Give wrong details twice. Verification locks and the conversation goes to a person.
- After an offer, reply "yes, but wait". Only an exact "yes", "confirm" or "go ahead", or
  the Confirm button, issues the refund. Anything else cancels the offer.
- Ask for a person at any point, or press "Talk to a person".

Refunds are remembered until the server restarts. Restart it to start again.

## Tests

Code tests use a stand-in for the model, so they need no key and cost nothing:

```
python -m scripts.test_verification
python -m scripts.test_handoff
python -m scripts.test_returns
python -m scripts.test_panel
python -m scripts.test_web
python -m scripts.test_voice
```

The scripted conversations call the real model, so they need the key and cost a little.
There are 28. Each one checks the tool calls, the recorded events and the final state, not
only the wording of the replies. The number is how many times to run each one (default 3):

```
python -m scripts.scenarios 1
```

## Where things are

| File | What it does |
|---|---|
| `bookly/agent.py` | The single entry point, `handle_turn`: one customer message in; the reply, the events and the new state out. Holds the prompts and the loop. |
| `bookly/state.py` | Works out the phase from the events and lists the tools allowed in each phase. |
| `bookly/tools.py` | The tools the model can ask for, and the code that runs them. |
| `bookly/verification.py` | Checks an order number and one detail. Cleans up spoken numbers first. |
| `bookly/returns.py` | The return rules, the open offer, and the fixed wording of the offer and the receipt. |
| `bookly/payments.py` | The mock payment system. The only code that issues a refund. |
| `bookly/policy.py` | Keyword search over the knowledge file, `bookly/data/policy.md`. |
| `bookly/handoff.py` | Spots a plain request for a person and builds the ticket. |
| `bookly/events.py` | The event record, with a list of every event type. |
| `bookly/panel.py` | The customer panel, built from the events. |
| `bookly/web.py` | The web server for the chat and voice pages. |
| `bookly/speech.py` | The optional Deepgram voice. It only reads out text the agent has already decided to say. |
| `bookly/uat_log.py` | Writes each conversation's events to `logs/`. |
| `bookly/cli.py` | The terminal chat. |
| `bookly/config.py` | The model name, the limits and the key loading, in one place. |
| `bookly/data/orders.json` | The mock customers and orders. |
| `bookly/static/` | The two pages, the shop styling, a font and two pictures. |
| `scripts/` | The code tests and the scripted conversations. |

## Limits of this prototype

- The data is mock. The return window uses a fixed pretend date, `MOCK_TODAY` in
  `bookly/config.py` (2026-11-21), so the demo and the tests give the same answer whenever
  they are run.
- Conversations and refunds are kept in memory and forgotten when the server restarts. The
  server handles one turn at a time and listens on this machine only.
- Verification is an order number plus one detail. A real shop would use a signed-in session.
- The agent refunds at most $50 in total per customer and makes one refund per order.
  Anything over the limit goes to a person.
- Policy search matches keywords, so a question worded in a way the keyword lists did not
  anticipate finds nothing. The agent then says it has no answer and offers a person.
- Voice uses Chrome's built-in speech recognition, hold-to-talk only. It was tested on
  desktop Chrome on one machine.
- The pictures on the shop page are from Unsplash and are credited on the page.
