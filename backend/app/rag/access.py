"""Access control for retrieval.

This is the enforcement point for the product's central rule: a visitor must
never retrieve a chunk from a document they have not unlocked. The filter is
applied to the vector search itself, not to its results — locked content is
never loaded, ranked, or sent to a model, so it cannot leak through an answer
even if the UI were bypassed entirely.

Two product modes resolve here:
  Portfolio mode (levels on)  — scope is the unlocked levels' documents
  Knowledge mode (levels off) — scope is everything
"""

from __future__ import annotations

from dataclasses import dataclass

from app.portfolio.models import PortfolioConfig
from app.portfolio.progress import Progress
from app.portfolio.unlocking import resolve_unlocked
from app.services.registry import DocumentRegistry


@dataclass(frozen=True)
class AccessPolicy:
    """The document scope one visitor is allowed to search."""

    allowed_document_ids: list[str]
    unlocked_level_ids: frozenset[str]
    unrestricted: bool

    @property
    def is_empty(self) -> bool:
        """True when the visitor can search nothing at all."""
        return not self.unrestricted and not self.allowed_document_ids

    def filter_for_store(self) -> list[str] | None:
        """The value to hand the vector store: None means no filter."""
        return None if self.unrestricted else self.allowed_document_ids


def build_policy(
    config: PortfolioConfig,
    registry: DocumentRegistry,
    progress: Progress,
) -> AccessPolicy:
    """Resolve what this visitor may search, from what they have solved."""
    # Knowledge mode, or no levels configured at all: behave exactly like the
    # original app — every indexed document is searchable.
    if not config.levels_active:
        return unrestricted_policy()

    unlocked = resolve_unlocked(config, progress.solved)
    allowed = registry.documents_for_levels(unlocked, config.entry_level_id())
    return AccessPolicy(
        allowed_document_ids=allowed,
        unlocked_level_ids=frozenset(unlocked),
        unrestricted=False,
    )


def unrestricted_policy() -> AccessPolicy:
    """Unrestricted scope, for knowledge mode and owner-side tools."""
    return AccessPolicy(
        allowed_document_ids=[],
        unlocked_level_ids=frozenset(),
        unrestricted=True,
    )


# Kept under its previous name so existing callers keep working.
admin_policy = unrestricted_policy
