"""Deciding whether a retrieved chunk is evidence or merely nearby.

Vector search always returns *something*, and a small embedding model scores
a chunk highly for sharing a topic with the question — "software developer"
is near "what did they do as a developer intern?" — whether or not the chunk
answers it. Similarity alone cannot tell those apart, so each candidate is
judged on two independent signals:

  semantic  cosine similarity from the vector store (already computed)
  lexical   how much of the question's *distinctive* vocabulary the chunk
            contains, weighted by IDF over the whole index — so words that
            appear everywhere ("developer", "work") count for little and words
            that pick out one thing ("intern", "Kafka", a project name) count
            for a lot

A chunk is STRONG evidence when

  semantic + LEXICAL_WEIGHT * lexical >= EVIDENCE_MIN_SCORE

(so a close paraphrase can pass on similarity alone, and a moderate match
passes when it also shares the question's distinctive words), or when it is a
*distinctive* semantic match — similar enough, and clearly ahead of every
other candidate — which is how a paraphrase with no shared words ("hobbies"
for "trail running and woodworking") earns trust. Everything else is WEAK and
is never quoted as an answer. Every threshold is a named setting in
`app/config.py`, with the reasoning for its value.

This module is pure: it takes hits and returns judgements, and never decides
access. Access is enforced before any hit reaches it.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from app.config import settings

# General English function words, pronouns, and question words. Not a list of
# "unhelpful" portfolio vocabulary — IDF handles that from the corpus itself.
STOPWORDS = frozenset("""
a about above after again against all also am an and any are as at be because
been before being below between both but by can could did do does doing down
during each ever few for from further had has have having he her here hers
herself him himself his how i if in into is it its itself just me more most my
myself no nor not now of off on once only or other our ours out over same
she should so some such than that the their theirs them themselves then there
these they this those through to too under until up very was we were what when
where which while who whom why will with would you your yours yourself tell
please know like get got one ones anything something thing things much many
""".split()) | frozenset("""
paragraph paragraphs sentence sentences word words brief briefly short
shortly summary summarize summarise quick quickly detail detailed details
explain describe list overview example examples simple simply
""".split())
# The second group is request phrasing — words about the *shape* of the
# answer ("in one paragraph", "briefly", "explain") rather than its subject.
# Left in, "who are you, in one paragraph?" is lexically a question about
# paragraphs, and any chunk containing the word looks like evidence.

_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#]*")


def _stem(word: str) -> str:
    """Light, predictable suffix stripping — enough to match owned/own, events/event."""
    if len(word) > 4 and word.endswith(("ies", "ied")):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


# Chinese has no spaces between words, so a run of Chinese characters counts
# as its overlapping pairs: 最喜欢吃 -> 最喜, 喜欢, 欢吃. Pairs that appear
# everywhere (什么, 喜欢) weigh little through the IDF weights, the same way
# "work" does in English. English text yields no pairs, so its scoring is
# unchanged. (Written without backslash escapes, like app/portfolio/jokes.py.)
_CJK_RUN = re.compile("[㐀-䶿一-鿿豈-﫿]+")


def terms(text: str) -> set[str]:
    """The content-bearing terms of a text, lower-cased and lightly stemmed."""
    out = set()
    for token in _TOKEN.findall(text.lower()):
        if token in STOPWORDS or len(token) < 2:
            continue
        out.add(_stem(token))
    for run in _CJK_RUN.findall(text):
        out.update(run[i : i + 2] for i in range(len(run) - 1))
    return out


# How alike a question and a heading must be to count as the same question.
# Chinese pairs change with every added character, so they get more room.
SAME_QUESTION = 0.85
SAME_QUESTION_ZH = 0.75


def same_question(question: str, heading: str) -> bool:
    """Whether a heading asks what the visitor asked, give or take small words.

    Both ways round: every distinctive word counts, so "Do you have kids?" is
    not "Do you want kids?". Across languages nothing matches.
    """
    asked, titled = terms(question), terms(heading)
    if not asked or not titled:
        return False
    if asked == titled:
        return len(asked) > 1 or _bare(question) == _bare(heading)
    needed = SAME_QUESTION_ZH if _CJK_RUN.search(question) else SAME_QUESTION
    return 2 * len(asked & titled) / (len(asked) + len(titled)) >= needed


# "When", "why" and "how" with the same words after them ask different things.
_ASKING = re.compile(r"\b(when|where|why|who|how (?:many|much|long|often|big)|how)\b", re.IGNORECASE)
_NEGATED = re.compile(r"\b(?:not|never|no|without)\b|n[’']t\b|[不没别]", re.IGNORECASE)


def asks_exactly(question: str, heading: str) -> bool:
    """Whether the passage under `heading` can be given as it is.

    Stricter than `same_question`, which leaves out the small words: "roles
    you're interested in" and "not interested in" are the same words to it.
    """
    if not same_question(question, heading):
        return False
    if bool(_NEGATED.search(question)) != bool(_NEGATED.search(heading)):
        return False
    asked, titled = (_ASKING.search(text) for text in (question, heading))
    return (asked and asked.group().lower()) == (titled and titled.group().lower())


def _bare(text: str) -> str:
    return "".join(char for char in text.lower() if char.isalnum())


def _matches(term: str, vocabulary: set[str]) -> bool:
    """Exact, or a shared stem of five or more letters (intern / internship)."""
    if term in vocabulary:
        return True
    if len(term) < 5:
        return False
    return any(
        len(other) >= 5 and (other.startswith(term) or term.startswith(other))
        for other in vocabulary
    )


@dataclass(frozen=True)
class TermWeights:
    """Inverse document frequency over every chunk in the index.

    Computed from all chunks, locked ones included: the weights are only ever
    used to score, never shown, and a word's rarity says nothing about what a
    locked chunk contains.
    """

    idf: dict[str, float]
    unseen: float
    df: dict[str, int] = None  # type: ignore[assignment]
    n: int = 0

    @classmethod
    def from_texts(cls, texts: list[str]) -> "TermWeights":
        n = len(texts)
        df: dict[str, int] = {}
        for text in texts:
            for term in terms(text):
                df[term] = df.get(term, 0) + 1
        idf = {t: math.log((n + 1) / (count + 1)) + 1.0 for t, count in df.items()}
        return cls(idf=idf, unseen=math.log(n + 1) + 1.0, df=df, n=n)

    def distinctive(self, term: str) -> bool:
        """Whether a word picks something out, rather than appearing everywhere.

        A word in more than `DISTINCTIVE_SHARE` of the portfolio's chunks
        ("work" in a portfolio) matches too much to count as a specific hit.
        """
        count = (self.df or {}).get(term, 0)
        return count <= max(1, DISTINCTIVE_SHARE * self.n)

    def weight(self, term: str) -> float:
        # A word the portfolio never uses is maximally distinctive: if the
        # question hinges on it, nothing here can be evidence for it.
        return self.idf.get(term, self.unseen)


def lexical_support(question: str, chunk_text: str, weights: TermWeights) -> float:
    """Share of the question's distinctive vocabulary present in the chunk, 0..1."""
    wanted = terms(question)
    if not wanted:
        return 0.0
    vocabulary = terms(chunk_text)
    total = sum(weights.weight(t) for t in wanted)
    found = sum(weights.weight(t) for t in wanted if _matches(t, vocabulary))
    return found / total if total else 0.0


@dataclass(frozen=True)
class Evidence:
    """One candidate chunk, with the two signals and the verdict."""

    hit: dict
    semantic: float
    lexical: float
    strong: bool

    @property
    def rank(self) -> float:
        return combined(self.semantic, self.lexical)


# Lexical support at or above this counts as "every distinctive word present"
# (allowing for float error in the weighted sum).
FULL_COVERAGE = 0.999

# A word found in more than this share of chunks isn't specific enough for a
# full match on it alone to relax the noise floor. A fifth: in a portfolio of
# a few documents, "work" or "project" clears it; "intern" or a project name
# does not.
DISTINCTIVE_SHARE = 0.2


def combined(semantic: float, lexical: float) -> float:
    """One evidence score: similarity, plus credit for distinctive shared words."""
    return semantic + settings.evidence_lexical_weight * lexical


def is_strong(semantic: float, lexical: float, gap: float, specific: bool = False) -> bool:
    """The evidence rule.

    `gap` is the lead over the next-best candidate; `specific` is whether
    every content word of the question is distinctive in this portfolio.
    """
    # The noise floor, relaxed only for a chunk that contains every word of a
    # *specific* question: very short questions ("what did they study?")
    # embed poorly, and a full match on rare words is evidence in itself. A
    # full match on a word that is everywhere ("work") is not.
    floor = (
        settings.evidence_full_match_min_score
        if lexical >= FULL_COVERAGE and specific
        else settings.retrieval_min_score
    )
    if semantic < floor:
        return False
    if combined(semantic, lexical) >= settings.evidence_min_score:
        return True
    return (
        semantic >= settings.evidence_distinct_min_score
        and gap >= settings.evidence_distinct_gap
    )


def chunk_label(hit: dict) -> str:
    """Everything a chunk is *about*: its text plus the metadata naming it."""
    filename = re.sub(r"\.[A-Za-z0-9]+$", "", hit.get("filename", "") or "")
    filename = re.sub(r"[-_.]+", " ", filename)
    return " ".join(
        part
        for part in (hit.get("title", ""), hit.get("section", ""), filename, hit.get("text", ""))
        if part
    )


def assess(
    hits: list[dict], questions: list[str], weights: TermWeights
) -> list[Evidence]:
    """Judge every hit, best first.

    `questions` holds the phrasings to measure lexical support against — the
    question as asked and, for a follow-up, the question widened with recent
    context. The better of the two counts, so context can resolve "it"
    without the extra words diluting a question that stood on its own.
    """
    asked = terms(questions[0]) if questions else set()
    specific = bool(asked) and all(weights.distinctive(t) for t in asked)

    scored = []
    for hit in hits:
        semantic = hit.get("score")
        # A store that reports no score (a stub, or a scoreless backend) is
        # trusted as it always was rather than guessed at.
        semantic = 1.0 if semantic is None else float(semantic)
        text = chunk_label(hit)
        lexical = max((lexical_support(q, text, weights) for q in questions if q), default=0.0)
        scored.append((hit, semantic, lexical))

    judged = []
    for index, (hit, semantic, lexical) in enumerate(scored):
        # The lead over the next-best candidate of *any* document. Measuring
        # only against other documents would make every chunk "distinctive"
        # whenever a single document is in scope — the usual state for a
        # first-time visitor. A lone candidate has no lead to speak of.
        others = [s for i, (_, s, _) in enumerate(scored) if i != index]
        gap = semantic - max(others) if others else 0.0
        judged.append(
            Evidence(
                hit=hit, semantic=semantic, lexical=lexical,
                strong=is_strong(semantic, lexical, gap, specific),
            )
        )
    return sorted(judged, key=lambda e: e.rank, reverse=True)
