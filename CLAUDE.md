# Bookly agent: working rules

This repo is my (Jessica's) Decagon Solutions Engineering take-home: a customer support agent for a fictional online bookstore, "Bookly". Read `docs/framing.md` before doing anything; it holds every decision made so far. The assignment PDF is authoritative over it.

## What I need from you
- I'm a pre-sales solutions engineer, not a full-time engineer. I must understand and be able to defend every decision and every line in an interview. Explain each file in plain terms I can repeat.
- Be opinionated: pick one recommendation with its trade-off, and challenge anything I couldn't defend to a skeptical Decagon interviewer.
- Keep scope small. Cut anything that doesn't serve the three required behaviors (multi-turn, a tool call, a clarifying question), the agreed scope in `docs/framing.md`, or the argument in the deck. Do not narrow or widen scope without asking.
- Do not reopen settled decisions unless I ask or a build problem forces it. If one does, say what changed and propose the edit to `docs/framing.md`.

## How to build
- One rung at a time, in the order in `docs/framing.md`. Before writing code: say what the rung contains, propose the file layout, and wait for my yes.
- Python, the Anthropic API called directly (tool use). No agent framework and no all-in-one agent platform; the assignment requires direct orchestration.
- Core design: the model proposes; code decides, enforces limits, runs tools, and records events. The model can never move money. State is derived from recorded facts, never from the model's say-so.
- Keep it runnable from a clean checkout: dependencies pinned, the model name in one config line, the API key read from an environment variable and never committed.
- After each rung: rerun the scripted conversations, show me the result, and commit with a clear message.

## Honesty rules
- Mark unverified claims and assumptions explicitly. Do not invent benchmarks, latency targets, or prices.
- Decagon facts come only from their public pages; their internals are unknown. Say "the same idea in miniature, with the enforcement layer built by hand", never "unlike Decagon".

## On hold
- Deck copy and README drafts are on hold until I say otherwise.

## Communication
- Never send anything to another person. Drafts only, for me to review and send.
