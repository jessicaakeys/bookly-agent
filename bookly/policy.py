"""Policy search: find the sections of the knowledge file that share words with a question.

Pure code; no model, no API. The model only gets the sections this returns. If nothing
matches, there is no grounded answer and the agent must say so and offer a person.
A real product would use a proper search; whole-word matching is enough for eight sections.
"""
import re
from pathlib import Path

POLICY_FILE = Path(__file__).parent / "data" / "policy.md"
MAX_SECTIONS = 2  # most sections returned for one question

# Words too common to say anything about which section is meant.
_IGNORED = {
    "the", "and", "for", "you", "your", "can", "how", "what", "when", "where", "does", "did",
    "are", "have", "has", "with", "from", "that", "this", "about", "there", "will", "would",
    "get", "any", "not", "book", "books", "bookly", "order", "orders", "policy", "policies",
    "item", "items", "keywords", "customer",
}


def _words(text: str) -> set:
    """Lowercase whole words, minus very short and very common ones, ignoring a final 's'."""
    found = set()
    for word in re.findall(r"[a-z]+", text.lower()):
        if len(word) < 3 or word in _IGNORED:
            continue
        found.add(word[:-1] if word.endswith("s") and len(word) > 3 else word)
    return found


def load_sections() -> list:
    """Split the file at each '## ' heading into {'title': ..., 'text': ...}."""
    sections = []
    for chunk in POLICY_FILE.read_text(encoding="utf-8").split("\n## ")[1:]:
        title, _, body = chunk.partition("\n")
        sections.append({"title": title.strip(), "text": body.strip()})
    return sections


def search(query: str) -> list:
    """Return up to MAX_SECTIONS sections sharing at least one word with the query, best first."""
    query_words = _words(query)
    scored = []
    for section in load_sections():
        shared = query_words & _words(section["title"] + " " + section["text"])
        if shared:
            scored.append((len(shared), section))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [section for _score, section in scored[:MAX_SECTIONS]]
