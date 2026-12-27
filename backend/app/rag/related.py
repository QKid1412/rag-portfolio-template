"""What to ask next: questions the owner has already answered.

The headings of question-and-answer documents are questions, so the passages
found for one question also say which others are close to it. Only passages
this visitor may read are looked at, so nothing here hints at a closed tier,
and every question offered has an answer.
"""

from __future__ import annotations

from app.portfolio.jokes import language
from app.portfolio.resources import is_contact_question, is_sensitive_question
from app.rag.conversation import Turn
from app.rag.evidence import same_question

MAX_RELATED = 3
MAX_CHARS = 120


def related_questions(
    question: str, hits: list[dict], answered: set[str], history: list[Turn] | None
) -> list[str]:
    """Up to three headings near `question`, nearest first.

    `answered` holds the headings the reply came from.
    """
    asked = [question, *answered] + [t.content for t in history or [] if t.role == "user"]
    found: list[str] = []
    for hit in sorted(hits, key=lambda hit: hit.get("score") or 0.0, reverse=True):
        heading = " ".join((hit.get("section") or "").split())
        if not heading.endswith(("?", "？")) or len(heading) > MAX_CHARS:
            continue
        # Those get "ask me directly", which leads nowhere from here.
        if is_sensitive_question(heading) or is_contact_question(heading):
            continue
        if heading in answered or any(same_question(heading, other) for other in [*asked, *found]):
            continue
        found.append(heading)
        if len(found) == MAX_RELATED:
            break
    return found


def readable(
    question: str, headings: list[str], translated: list[str], covered: set[str]
) -> list[str]:
    """The headings a visitor asking `question` can read, minus those covered.

    `translated` is what the model made of them, used only when it returned
    one for each. Anything not in the visitor's language is left out.
    """
    lang = language(question)
    texts = translated if len(translated) == len(headings) else headings
    return [
        text
        for heading, text in zip(headings, texts)
        if heading not in covered and language(text) == lang
    ]
