"""External resources the conversation is allowed to offer.

Every resource is derived from the owner's configured footer contacts, which
stay the single source of truth for how to reach them (§20). Nothing here
invents a URL, and no URL reaches the visitor that the owner did not type into
the console — the language model only ever names a resource *id*, which is
resolved against this list on the server.

Which question a resource suits is configuration too: a contact carries
`topics`, and an owner who leaves that blank gets a sensible default inferred
from the icon slug they already chose.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.portfolio.models import ContactLink, PortfolioConfig

# What a resource can be good for. Small on purpose: these are the shapes of
# question a portfolio actually gets, not a taxonomy.
TOPICS = ("career", "code", "projects", "contact")

# Question wording -> topic. Matched as whole words against the question, so
# "worked" doesn't fire on "network".
TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "career": (
        "experience", "career", "employment", "job", "jobs", "role", "roles",
        "resume", "cv", "background", "company", "companies", "employer",
        "worked", "work history", "position", "positions", "hired", "tenure",
        "profile", "linkedin",
    ),
    "code": (
        "code", "codebase", "repo", "repos", "repository", "source",
        "implementation", "implement", "github", "open source", "commit",
        "library", "package", "snippet", "pull request",
    ),
    "projects": (
        "project", "projects", "portfolio", "built", "build", "case study",
        "demo", "website", "site", "blog", "article", "writing", "wrote",
        "side project", "showcase",
    ),
    "contact": (
        "contact", "reach", "email", "e-mail", "touch", "hire", "hiring",
        "available", "availability", "message", "connect", "talk", "call",
        "chat with you", "work together", "collaborate", "freelance",
    ),
}

# Fallback topics for a contact whose owner never set any, keyed on the icon
# slug they picked. Unknown slugs are treated as a way to reach the owner,
# which is the safe reading of "I put a link in my footer".
DEFAULT_TOPICS: dict[str, tuple[str, ...]] = {
    "linkedin": ("career", "contact"),
    "github": ("code", "projects"),
    "website": ("projects",),
    "site": ("projects",),
    "blog": ("projects",),
    "email": ("contact",),
    "mail": ("contact",),
}


@dataclass(frozen=True)
class Resource:
    """One offerable resource, resolved from a configured contact."""

    id: str
    label: str
    # The structured action a client should render. Deliberately two kinds.
    type: str  # external_link | contact
    icon: str
    url: str
    topics: tuple[str, ...]

    def offer_line(self) -> str:
        """How this resource is described to a language model."""
        return f"{self.id}: {self.label} — good for questions about {', '.join(self.topics)}"


def _topics_for(contact: ContactLink) -> tuple[str, ...]:
    explicit = tuple(t for t in contact.topics if t in TOPICS)
    if explicit:
        return explicit

    slug = (contact.icon or contact.label or contact.kind).strip().lower()
    if slug in DEFAULT_TOPICS:
        return DEFAULT_TOPICS[slug]
    return ("contact",) if contact.kind == "email" else ("contact",)


def available_resources(config: PortfolioConfig) -> list[Resource]:
    """Every resource the owner has enabled, in their configured order."""
    return [
        Resource(
            id=contact.id,
            label=contact.label,
            type="contact" if contact.kind == "email" else "external_link",
            icon=contact.icon or contact.kind,
            url=contact.href,
            topics=_topics_for(contact),
        )
        for contact in config.footer.visible_contacts()
    ]


def _matched_topics(question: str) -> set[str]:
    text = f" {re.sub(r'[^a-z0-9 ]+', ' ', question.lower())} "
    return {
        topic
        for topic, keywords in TOPIC_KEYWORDS.items()
        if any(f" {keyword} " in text for keyword in keywords)
    }


def is_contact_question(question: str) -> bool:
    """Whether the visitor is asking how to get in touch.

    "How do I reach you" is not a gap in the portfolio when the owner has
    configured contact options — it is answered by them. Callers use this to
    lead with the offer instead of apologising for missing knowledge.
    """
    return "contact" in _matched_topics(question)


def named_resources(config: PortfolioConfig, question: str) -> list[Resource]:
    """Configured resources the question names outright ("your GitHub").

    Matched on whole words of the owner's own label or icon slug, so a
    platform is recognised because the owner configured it — not because it
    is on a list here.
    """
    words = set(re.sub(r"[^a-z0-9 ]+", " ", question.lower()).split())
    return [
        resource
        for resource in available_resources(config)
        if {resource.label.lower(), resource.icon.lower()} & words
    ]


def suggest(
    config: PortfolioConfig, question: str, limit: int = 2
) -> list[Resource]:
    """Resources worth offering alongside an answer to `question`.

    Returns nothing when the question doesn't obviously call for one — a link
    dropped under every answer stops reading as a suggestion and starts
    reading as furniture.
    """
    topics = _matched_topics(question)
    if not topics:
        return []

    resources = available_resources(config)
    ranked = [
        resource
        for resource in resources
        if topics.intersection(resource.topics)
    ]
    # A direct "how do I contact you" should lead with the contact options.
    if "contact" in topics:
        ranked.sort(key=lambda r: 0 if "contact" in r.topics else 1)
    return ranked[:limit]


def resolve(config: PortfolioConfig, ids: list[str], limit: int = 2) -> list[Resource]:
    """Turn model-supplied resource ids into configured resources.

    Anything that isn't a currently-enabled contact id is dropped, which is
    what stops a generated URL — or a hallucinated id — from ever reaching a
    visitor as a clickable action.
    """
    by_id = {resource.id: resource for resource in available_resources(config)}
    seen: set[str] = set()
    out: list[Resource] = []
    for raw in ids:
        resource = by_id.get(str(raw).strip())
        if resource and resource.id not in seen:
            seen.add(resource.id)
            out.append(resource)
        if len(out) >= limit:
            break
    return out
