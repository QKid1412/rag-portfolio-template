"""Provider-agnostic contracts for answer generation and grading.

The RAG core depends on these types only, never on a vendor SDK. Adding a
provider means implementing `LLMProvider` and registering it in `factory.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from app.llm.drafts import OnDraft

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.portfolio.resources import Resource


@dataclass
class Passage:
    """One retrieved chunk, as handed to a provider for grounding."""

    text: str
    document_id: str
    filename: str
    score: float | None = None
    level_id: str | None = None
    level_name: str | None = None
    # The heading it stood under. In a question-and-answer document that is
    # the question, without which "No, never." says nothing.
    section: str = ""


@dataclass
class Persona:
    """Who the assistant is speaking for, and on which site.

    Every field is owner configuration, and any of them may be blank. The
    assistant represents the portfolio's *owner*; `site_name` is only the
    name of the page it is on, never a character it plays. A blank `name`
    means the owner's name is unknown — providers must not fill it in.
    """

    site_name: str = ""
    name: str = ""
    headline: str = ""
    bio: str = ""
    voice: str = ""
    # One of `app.portfolio.models.Tone`, or blank for no preset.
    tone: str = ""


@dataclass
class GenerationContext:
    """Structured context for one answer, assembled from portfolio data.

    Kept as data rather than as prose so the prompt stays small and each part
    can be included, trimmed, or dropped independently.
    """

    persona: Persona = field(default_factory=Persona)
    # Recent conversation, oldest first, for resolving references only.
    history: list[tuple[str, str]] = field(default_factory=list)
    # Resources the generator may offer, by id. It never sees a URL.
    resources: list["Resource"] = field(default_factory=list)
    # False when the owner turned citations off: answers must not name files.
    name_documents: bool = True
    # Whether a light question about everyday life may get a joke instead of a
    # grounded answer (state "playful").
    banter: bool = False
    # Whether the first passage is the owner's own facts (OWNER_FACTS_NAME).
    has_owner_facts: bool = False
    # A question about the owner's feelings or the people close to them: the
    # answer may only restate what the owner wrote.
    exact: bool = False
    # A question about work: a plain answer from the evidence, never a joke.
    serious: bool = False
    # Called with the answer as it is being written, by providers that can.
    on_draft: OnDraft | None = None
    # Questions to offer next, for the model to translate for the visitor.
    # Empty when they are in the visitor's language already.
    next_questions: list[str] = field(default_factory=list)


@dataclass
class Answer:
    """A generated answer, what it cited, and whether it is grounded.

    `cited` holds 0-based indices into the passage list. An empty list means
    the provider used no passage, which the caller may treat as "cite all" or
    "cite none" depending on context.

    `state` is the generator's own report of whether the evidence supported an
    answer: "answered" or "unknown", or "playful" for an obvious joke that
    claims nothing (only when the context allows banter). The caller decides what an unknown means
    conversationally — it is the difference between "I don't have that" and
    "that's deeper in the portfolio", and only the caller knows which.

    `resources` holds ids from the offered list. Ids, never URLs, so a model
    cannot invent a link.
    """

    text: str
    cited: list[int] = field(default_factory=list)
    state: str = "answered"
    resources: list[str] = field(default_factory=list)
    # `GenerationContext.next_questions` in the visitor's language.
    next_questions: list[str] = field(default_factory=list)
    # What the generator took the question to be about: "work", "life" or "".
    about: str = ""


@dataclass
class Verdict:
    """Result of grading a visitor's challenge answer."""

    correct: bool
    feedback: str
    confidence: float | None = None
    # False when nothing was judged (not a number, the grader was down): such
    # an answer doesn't use up one of the visitor's tries.
    judged: bool = True


@runtime_checkable
class LLMProvider(Protocol):
    """What the portfolio needs from a language model.

    Implementations must never raise for ordinary failures — degrade and return
    a usable result instead, so a provider outage cannot take the site down.
    """

    name: str

    @property
    def available(self) -> bool:
        """Whether this provider can currently serve requests."""
        ...

    def generate_answer(
        self,
        question: str,
        passages: list[Passage],
        context: GenerationContext | None = None,
    ) -> Answer:
        """Answer `question` grounded strictly in `passages`.

        `context` carries the portfolio's voice, the recent conversation, and
        the resources that may be offered. It is optional so a minimal
        provider — or a test double — stays valid.
        """
        ...

    def summarize(self, text: str) -> str | None:
        """One-or-two sentence factual summary, or None when unsupported."""
        ...

    def evaluate_answer(
        self, question: str, expected: str, given: str
    ) -> Verdict:
        """Judge whether `given` is semantically equivalent to `expected`."""
        ...
