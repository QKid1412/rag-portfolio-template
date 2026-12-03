"""Local processor (Mode B) — the no-API-key path.

Retrieval still runs; the answer is quoted from the retrieved text rather than
paraphrased by a model. Nothing here calls out to a network service, and
nothing here can hallucinate: every word the visitor reads either comes from
the owner's own documents or from a fixed frame around them.

What this mode *can* do better than dumping a chunk is choose which part of a
chunk to quote, which is why it scores sentences against the question before
excerpting. What it deliberately does not do is pretend to synthesize.

Challenge grading uses embedding cosine similarity against the expected
answer, so it stays tolerant of natural language without needing an LLM.
"""

from __future__ import annotations

import math
import re
from typing import Callable

from app.llm.base import Answer, GenerationContext, Passage, Verdict

EmbedFn = Callable[[list[str]], list[list[float]]]

_WORD_RE = re.compile(r"[a-z0-9']+")
# Ignored when comparing answers by word overlap, so shared filler words don't
# inflate the score of an otherwise wrong answer.
_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "because", "been", "but", "by",
    "for", "from", "had", "has", "have", "he", "her", "his", "i", "in", "is",
    "it", "its", "of", "on", "or", "she", "so", "that", "the", "their", "them",
    "then", "there", "they", "this", "to", "was", "were", "with", "you", "your",
    # Question words: every question has them, so matching on them picks the
    # sentence that happens to contain "what", not the one that answers.
    "what", "which", "who", "why", "how", "when", "where", "did", "do", "does",
    "me", "my",
}


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD_RE.findall(text.lower()) if w not in _STOPWORDS}


def _readable(text: str) -> str:
    """Tidy a raw chunk for display.

    The local processor quotes source text verbatim rather than paraphrasing
    it, so Markdown scaffolding from the original file would otherwise leak
    into the answer as literal `##` and `*` characters.
    """
    lines = []
    for line in text.strip().splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            stripped = stripped.lstrip("#").strip()
        if stripped.startswith(("- ", "* ")):
            stripped = "• " + stripped[2:]
        lines.append(stripped)

    # Collapse runs of blank lines left behind by the stripping above.
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def _best_excerpt(text: str, question: str, limit: int) -> str:
    """The passage's most on-topic stretch, rather than just its first N chars.

    Scores each sentence by overlap with the question and returns a window
    around the best one. Still verbatim — this only chooses *where* to quote.
    """
    # Markdown headings are structure, not prose. Left in, they end up
    # mid-quote once sentences are rejoined ("…## Profile This example…").
    sentences = [
        s.strip()
        for s in _SENTENCE_RE.split(text)
        if s.strip() and not s.strip().startswith("#")
    ]
    if len(sentences) <= 2:
        return text[:limit]

    wanted = _tokens(question)
    if not wanted:
        return text[:limit]

    scores = [len(wanted & _tokens(s)) for s in sentences]
    if not any(scores):
        return text[:limit]

    best = max(range(len(sentences)), key=lambda i: scores[i])
    # One sentence of lead-in so the quote doesn't open mid-thought, and two
    # of follow-through. Wider than that stops being a quote and starts being
    # the chunk again.
    start = max(0, best - 1)

    window: list[str] = []
    length = 0
    for sentence in sentences[start : best + 3]:
        if length + len(sentence) > limit and window:
            break
        window.append(sentence)
        length += len(sentence) + 1

    excerpt = " ".join(window)
    return f"…{excerpt}" if start > 0 else excerpt


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


class LocalProvider:
    """Answers from retrieved text directly; grades with embedding similarity."""

    name = "local"

    def __init__(
        self,
        embed_fn: EmbedFn | None = None,
        similarity_threshold: float = 0.62,
        excerpt_chars: int = 600,
    ) -> None:
        self._embed = embed_fn
        self.similarity_threshold = similarity_threshold
        self.excerpt_chars = excerpt_chars

    @property
    def available(self) -> bool:
        # The local processor has no external dependency, so it is always ready.
        return True

    # -- answering -------------------------------------------------------

    def generate_answer(
        self,
        question: str,
        passages: list[Passage],
        context: GenerationContext | None = None,
    ) -> Answer:
        """Quote the strongest matching excerpt, framed as the owner's own words.

        The frame is fixed text, not generated personality: local mode has no
        model, and inventing a voice for someone out of nothing is exactly
        what this product must not do.
        """
        if not passages:
            return Answer(text="", cited=[], state="unknown")

        top = passages[0]
        excerpt = _readable(_best_excerpt(top.text, question, self.excerpt_chars))

        lines = ["Here's what I have on that, in my own words:", "", excerpt]

        # Point at the other documents that matched so the visitor knows where
        # else to look. Local mode cannot synthesize across passages. Not when
        # the owner turned citations off: then no file is named anywhere.
        others = []
        if context is not None and not context.name_documents:
            passages = passages[:1]
        seen = {top.document_id}
        for passage in passages[1:]:
            if passage.document_id not in seen:
                seen.add(passage.document_id)
                others.append(passage.filename)
        if others:
            lines += ["", f"There's more on this in {', '.join(others)}."]

        return Answer(text="\n".join(lines), cited=[0], state="answered")

    # -- summarizing -----------------------------------------------------

    def summarize(self, text: str) -> str | None:
        """No local summarizer; the admin panel shows the filename instead."""
        return None

    # -- grading ---------------------------------------------------------

    def _similarity(self, expected: str, given: str) -> float:
        """Cosine similarity of embeddings, falling back to word overlap."""
        if self._embed:
            try:
                vectors = self._embed([expected, given])
                if len(vectors) == 2:
                    return _cosine(vectors[0], vectors[1])
            except Exception:
                pass

        expected_tokens, given_tokens = _tokens(expected), _tokens(given)
        if not expected_tokens or not given_tokens:
            return 0.0
        union = expected_tokens | given_tokens
        return len(expected_tokens & given_tokens) / len(union)

    def evaluate_answer(self, question: str, expected: str, given: str) -> Verdict:
        given = given.strip()
        if len(given) < 2:
            return Verdict(
                correct=False,
                feedback="Write a little more and I'll take another look.",
                confidence=0.0,
            )

        score = self._similarity(expected, given)
        correct = score >= self.similarity_threshold
        return Verdict(
            correct=correct,
            feedback=(
                "That matches what I know."
                if correct
                else "Not quite. Explore this level a little more and try again."
            ),
            confidence=round(score, 4),
        )
