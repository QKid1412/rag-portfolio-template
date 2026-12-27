"""Access control for retrieval.

This is the enforcement point for the product's central rule: a visitor must
never retrieve a chunk from a document they may not read. The filter is
applied to the vector search itself, not to its results — closed content is
never loaded, ranked, or sent to a model, so it cannot leak through an answer
or a citation even if the UI were bypassed entirely.

A document may be read when its tier is open to the visitor (see
`portfolio/unlocking.py`) and, if it belongs to one invitation, the visitor
holds that invitation. Documents with no tier belong to the first public
tier; with no public tier they stay closed. Documents whose tier was deleted
or disabled stay closed.

Only a portfolio with no tiers at all is unrestricted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from app.portfolio.models import PortfolioConfig
from app.portfolio.progress import Progress
from app.portfolio.unlocking import Access, resolve_access
from app.services.registry import DocumentRegistry, is_ready


@dataclass(frozen=True)
class AccessPolicy:
    """The document scope one visitor is allowed to search."""

    allowed_document_ids: list[str]
    unlocked_level_ids: frozenset[str]
    unrestricted: bool
    invitation_ids: frozenset[str] = field(default_factory=frozenset)

    @property
    def is_empty(self) -> bool:
        """True when the visitor can search nothing at all."""
        return not self.unrestricted and not self.allowed_document_ids

    def filter_for_store(self) -> list[str] | None:
        """The value to hand the vector store: None means no filter."""
        return None if self.unrestricted else self.allowed_document_ids


def readable_documents(
    config: PortfolioConfig, registry: DocumentRegistry, access: Access
) -> list[str]:
    """Ids of the documents `access` may read."""
    fallback = config.entry_level_id()
    allowed: list[str] = []
    for doc in registry.list_documents():
        if not is_ready(doc):
            # Still uploading or indexing, or failed: never shown to anyone.
            continue
        # Unassigned documents take the public fallback. One whose tier was
        # deleted or disabled is not reassigned — a private document must
        # never become public because its tier went away.
        tier = doc.get("level_id") or fallback
        if access.can_read(tier, doc.get("invitation_id")):
            allowed.append(doc["id"])
    return allowed


def _has_private(config: PortfolioConfig, registry: DocumentRegistry) -> bool:
    """Whether anything is shared by invitation only. Knowledge mode turns
    the questions off; it never publishes what was shared privately."""
    if any(level.access == "invitation" for level in config.levels):
        return True
    return any(doc.get("invitation_id") for doc in registry.list_documents())


def build_policy(
    config: PortfolioConfig,
    registry: DocumentRegistry,
    progress: Progress,
    invitations: Iterable | None = None,
) -> AccessPolicy:
    """Resolve what this visitor may search, from what their token proves."""
    if not config.levels:
        # No tiers at all: everything is open, except what was reserved for an
        # invitation. That must not become public because its tier was deleted.
        documents = registry.list_documents()
        if not any(doc.get("invitation_id") for doc in documents):
            return unrestricted_policy()
        return AccessPolicy(
            allowed_document_ids=[
                doc["id"] for doc in documents if is_ready(doc) and not doc.get("invitation_id")
            ],
            unlocked_level_ids=frozenset(),
            unrestricted=False,
        )
    if not config.settings.levels_enabled and not _has_private(config, registry):
        # Knowledge mode with nothing shared privately: search everything.
        return unrestricted_policy()

    access = resolve_access(config, progress, invitations)
    return AccessPolicy(
        allowed_document_ids=readable_documents(config, registry, access),
        unlocked_level_ids=access.open_tiers,
        unrestricted=False,
        invitation_ids=access.invitations,
    )


def unrestricted_policy() -> AccessPolicy:
    """Unrestricted scope, for a portfolio without tiers and owner-side tools."""
    return AccessPolicy(
        allowed_document_ids=[],
        unlocked_level_ids=frozenset(),
        unrestricted=True,
    )
