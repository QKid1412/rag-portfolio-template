"""Provider-agnostic contracts for answer generation and grading.

The RAG core depends on these types only, never on a vendor SDK. Adding a
provider means implementing `LLMProvider` and registering it in `factory.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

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


@dataclass
class Answer:
    """A generated answer, what it cited, and whether it is grounded.

    `cited` holds 0-based indices into the passage list. An empty list means
    the provider used no passage, which the caller may treat as "cite all" or
    "cite none" depending on context.

    `state` is the generator's own report of whether the evidence supported an
    answer: "answered" or "unknown". The caller decides what an unknown means
    conversationally — it is the difference between "I don't have that" and
    "that's deeper in the portfolio", and only the caller knows which.

    `resources` holds ids from the offered list. Ids, never URLs, so a model
    cannot invent a link.
    """

    text: str
    cited: list[int] = field(default_factory=list)
    state: str = "answered"
    resources: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    """Result of grading a visitor's challenge answer."""

    correct: bool
    feedback: str
    confidence: float | None = None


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
