"""Turning a follow-up question into something retrievable.

"Why did you use it there?" retrieves nothing on its own — the subject lives
in the previous turn. This module resolves that reference by widening the
*retrieval query* with a little recent context, and nothing else.

Two deliberate constraints:

  * It never calls a model. Rewriting a follow-up with an LLM would add a
    round trip and a cost to every message, and would break the no-API-key
    mode this product promises.
  * It never grows without bound. Only the last few turns are considered, and
    the widened query is capped, so a long conversation costs the same as a
    short one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Words that only mean something relative to what was just said. Their
# presence is the strongest signal that a question is a follow-up.
#
# Personal pronouns are deliberately absent. On a portfolio "they", "he",
# "she", and "their" almost always mean the owner — "what do they do outside
# of work?" is a new question, not a follow-up to the last project — so they
# must not drag the previous topic into the search.
REFERRING = {
    "it", "its", "it's", "that", "this", "those", "these", "there",
    "one", "ones", "same", "above", "again", "instead", "else", "another",
    "second", "third", "former", "latter", "both", "either",
}

# Openers that continue a topic rather than introducing one.
CONTINUATIONS = (
    "why", "how long", "how big", "how many", "how hard", "was", "were",
    "did", "and", "but", "what about", "how about", "so", "then", "any",
    "which", "who else", "what else", "anything else", "more",
)

# The same in Chinese: a word that points back, or an opener that goes on.
# "This website" is what the visitor is looking at, not what was just said.
_REFERRING_ZH = re.compile(
    r"它|其中|[这那](?:个|些|样|里|时|次|件|种|段|是)(?!网站|页面|网页)|刚才|上面|前者|后者|^(?:那|然后|还有|后来)"
)
_CJK = re.compile(r"[\u4e00-\u9fff]")

_WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9'\-\.]*")

_STOPWORDS = {
    "a", "about", "actually", "all", "also", "an", "and", "any", "are", "as",
    "at", "be", "because", "been", "being", "both", "but", "by", "can",
    "could", "did", "do", "does", "each", "for", "from", "had", "has", "have",
    "here", "how", "i", "if", "in", "into", "is", "it", "its", "just", "like",
    "made", "make", "many", "me", "more", "most", "much", "my", "no", "not",
    "of", "on", "one", "only", "or", "other", "our", "out", "over", "own",
    "really", "same", "she", "so", "some", "such", "than", "that", "the",
    "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "up", "use", "used", "using", "very", "was",
    "we", "were", "what", "when", "where", "which", "while", "who", "why",
    "will", "with", "would", "you", "your",
}

# Bounds. Small enough that a follow-up costs about what a first question does.
MAX_TURNS = 4
MAX_CONTEXT_CHARS = 320
MAX_TERMS = 8


@dataclass(frozen=True)
class Turn:
    """One message of recent conversation, as replayed by the client."""

    role: str  # "user" | "assistant"
    content: str


def _words(text: str) -> list[str]:
    return _WORD_RE.findall(text)


def is_follow_up(question: str) -> bool:
    """Whether this question only makes sense against what came before."""
    words = [w.lower() for w in _words(question)]
    chinese = len(_CJK.findall(question))
    if chinese:
        # Four characters or fewer, and nothing named: "为什么？", "多久？".
        return bool(_REFERRING_ZH.search(question.strip())) or (chinese <= 4 and not words)
    if not words:
        return False
    if any(word in REFERRING for word in words):
        return True

    lowered = question.strip().lower()
    if lowered.startswith(CONTINUATIONS) and len(words) <= 8:
        return True
    # A very short question ("harder than that?", "scale?") almost always
    # continues the previous one.
    return len(words) <= 3


def salient_terms(text: str, limit: int = MAX_TERMS) -> list[str]:
    """Distinctive words from a message, most frequent first.

    Proper nouns and technology names survive this; filler does not. It is
    crude on purpose — the result is only ever used to bias a vector search,
    never shown to anyone.
    """
    counts: dict[str, int] = {}
    order: dict[str, int] = {}
    for position, raw in enumerate(_words(text)):
        word = raw.strip(".'-")
        lowered = word.lower()
        if len(lowered) < 3 or lowered in _STOPWORDS:
            continue
        counts[word] = counts.get(word, 0) + 1
        order.setdefault(word, position)

    ranked = sorted(counts, key=lambda w: (-counts[w], order[w]))
    return ranked[:limit]


def condense(question: str, history: list[Turn] | None) -> str:
    """The query to actually search with.

    A self-contained question is returned untouched — most questions are, and
    padding them with old context only blurs the search. A follow-up is
    widened with the previous question and the distinctive words from the last
    answer, which is enough to resolve "it", "that project", or "the second
    one" without replaying the conversation into the index.
    """
    question = question.strip()
    if not history or not is_follow_up(question):
        return question

    recent = [turn for turn in history if turn.content.strip()][-MAX_TURNS:]

    last_user = next(
        (t.content for t in reversed(recent) if t.role == "user"), ""
    )
    last_assistant = next(
        (t.content for t in reversed(recent) if t.role == "assistant"), ""
    )

    context_parts: list[str] = []
    if last_user:
        context_parts.append(last_user.strip())
    if last_assistant:
        context_parts.extend(salient_terms(last_assistant))

    context = " ".join(context_parts)[:MAX_CONTEXT_CHARS].strip()
    return f"{context} {question}".strip() if context else question


def recent_turns(history: list[Turn] | None, limit: int = MAX_TURNS) -> list[Turn]:
    """The slice of history worth handing a generator, oldest first."""
    if not history:
        return []
    return [turn for turn in history if turn.content.strip()][-limit:]
