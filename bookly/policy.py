"""Policy search: find the sections of the knowledge file that fit a question.

Pure code; no model, no API. A section fits when the question shares a word with the
section's title or its "Keywords" line. The sentences of a section are never searched, so a
passing word in a sentence cannot pull the section into an answer; the keywords decide.
The model gets the title and sentences of every section that fits. If none fits, there is
no grounded answer and the agent must say so and offer a person.
A real product would use a proper search; whole-word matching is enough for eight sections.
"""
import re
from pathlib import Path

POLICY_FILE = Path(__file__).parent / "data" / "policy.md"

# Words too common to say anything about which section is meant.
_IGNORED = {
    "the", "and", "for", "you", "your", "can", "how", "what", "when", "where", "does", "did",
    "are", "have", "has", "with", "from", "that", "this", "about", "there", "will", "would",
    "get", "any", "not", "back", "book", "books", "bookly", "order", "orders", "policy", "policies",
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
    """Split the file at each '## ' heading into {'title', 'keywords', 'text'}."""
    sections = []
    for chunk in POLICY_FILE.read_text(encoding="utf-8").split("\n## ")[1:]:
        title, _, body = chunk.partition("\n")
        keywords, _, text = body.strip().partition("\n")  # the first line is "Keywords: ..."
        sections.append({"title": title.strip(), "keywords": keywords, "text": text.strip()})
    return sections


def search(query: str) -> list:
    """Every section whose title or keywords share a word with the query, best match first."""
    query_words = _words(query)
    scored = []
    for section in load_sections():
        shared = query_words & _words(section["title"] + " " + section["keywords"])
        if shared:
            scored.append((len(shared), {"title": section["title"], "text": section["text"]}))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [section for _score, section in scored]
