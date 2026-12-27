"""Commit a reviewed draft into the live portfolio.

This is the only module in the setup package that writes anything. It runs
after the owner has looked at the draft and pressed Apply — never as a side
effect of importing.

Ordering matters: tiers are written before documents, so every document has a
tier to be assigned to at ingest time and no document is ever briefly
searchable at the wrong tier.
"""

from __future__ import annotations

import io
import re

from fastapi import UploadFile

from app.portfolio.models import Challenge, Level, PortfolioConfig
from app.portfolio.store import PortfolioStore
from app.rag.ingest import IngestionService
from app.setup.models import ApplyResponse, DraftIdentity, PortfolioDraft

# Draft question keys are free-form; level and challenge ids must be slugs.
_SLUG = re.compile(r"[^a-z0-9]+")


def _slug(value: str, fallback: str) -> str:
    slug = _SLUG.sub("-", value.lower()).strip("-")
    return (slug or fallback)[:48]


def _to_upload(title: str, content: str) -> UploadFile:
    """Wrap generated markdown as an upload so it takes the normal path.

    Reusing `IngestionService.ingest_upload` means imported documents are
    parsed, chunked, embedded, and registered exactly like hand-uploaded ones
    — no second ingestion path to keep in sync.
    """
    filename = f"{_slug(title, 'document')}.md"
    return UploadFile(filename=filename, file=io.BytesIO(content.encode("utf-8")))


def _apply_identity(config: PortfolioConfig, identity: DraftIdentity) -> None:
    """Write the reviewed identity — only what the owner left filled in.

    Blank means "keep what's there", so unticking nothing and clearing a
    field is how an owner keeps one setting while taking the rest. Theme,
    voice, copy, and contacts are never part of a draft and are never
    touched here.
    """
    if not identity.include:
        return
    if identity.site_name.strip():
        config.branding = config.branding.model_copy(
            update={"site_name": identity.site_name.strip()}
        )
    updates = {
        field: value.strip()
        for field, value in (
            ("name", identity.owner_name),
            ("headline", identity.headline),
            ("bio", identity.bio),
        )
        if value.strip()
    }
    if updates:
        config.owner = config.owner.model_copy(update=updates)


def apply_draft(
    draft: PortfolioDraft,
    store: PortfolioStore,
    ingestion: IngestionService,
    mode: str = "merge",
) -> ApplyResponse:
    """Write a reviewed draft into the portfolio. Returns what was created."""
    warnings: list[str] = []
    config = store.load()

    included_levels = [level for level in draft.levels if level.include]
    if not included_levels:
        return ApplyResponse(
            documents_created=0,
            levels_created=0,
            questions_created=0,
            warnings=["No levels were selected, so nothing was applied."],
        )

    # -- resolve level ids -------------------------------------------------
    existing_ids = {level.id for level in config.levels} if mode == "merge" else set()
    key_to_id: dict[str, str] = {}
    for level in included_levels:
        candidate = _slug(level.key or level.name, "level")
        suffix = 2
        while candidate in existing_ids:
            candidate = f"{_slug(level.key or level.name, 'level')}-{suffix}"
            suffix += 1
        existing_ids.add(candidate)
        key_to_id[level.key] = candidate

    # -- questions, grouped by the level they belong to --------------------
    questions_by_level: dict[str, list[Challenge]] = {}
    question_count = 0
    for index, question in enumerate(draft.questions):
        if not question.include:
            continue
        if question.level_key not in key_to_id:
            continue
        if not question.prompt.strip():
            continue

        try:
            challenge = Challenge(
                id=_slug(question.key or f"q-{index}", f"q-{index}"),
                type=question.type,
                prompt=question.prompt.strip(),
                expected=question.expected.strip(),
                options=question.options,
                hint=question.hint or None,
                order=index + 1,
            )
        except ValueError as exc:
            # A question the owner left half-finished shouldn't abort the
            # whole import; skip it and say which one.
            warnings.append(f"Skipped a question ({question.prompt[:40]}…): {exc}")
            continue

        questions_by_level.setdefault(question.level_key, []).append(challenge)
        question_count += 1

    # -- build the tiers ---------------------------------------------------
    base_order = (
        max((level.order for level in config.levels), default=0) if mode == "merge" else 0
    )
    new_levels: list[Level] = []
    for position, level in enumerate(included_levels, start=1):
        challenges = questions_by_level.get(level.key, [])
        if challenges and level.access != "challenge":
            # Only optional tiers ask questions.
            question_count -= len(challenges)
            warnings.append(
                f"“{level.name.strip()}” isn't optional, so its questions were left out."
            )
            challenges = []
        if level.access == "challenge" and not challenges:
            warnings.append(
                f"“{level.name.strip()}” has no questions, so it stays closed until "
                "you add some in Access tiers."
            )
        new_levels.append(
            Level(
                id=key_to_id[level.key],
                name=level.name.strip(),
                subtitle=level.subtitle.strip(),
                description=level.description.strip(),
                order=base_order + position,
                access=level.access,
                required_correct=max(1, level.required_correct),
                challenges=challenges,
            )
        )

    # -- replace mode clears what was there --------------------------------
    if mode == "replace":
        for record in list(ingestion.registry.list_documents()):
            try:
                ingestion.delete_document(record["id"])
            except Exception as exc:
                warnings.append(f"Couldn't remove '{record.get('filename')}': {exc}")
        config.levels = new_levels
    else:
        config.levels = config.levels + new_levels

    _apply_identity(config, draft.identity)
    store.save(config)

    # -- documents ---------------------------------------------------------
    created = 0
    for document in draft.documents:
        if not document.include or not document.content.strip():
            continue
        level_id = key_to_id.get(document.level_key)
        if level_id is None:
            warnings.append(
                f"'{document.title}' had no matching level and was skipped."
            )
            continue
        try:
            record = ingestion.ingest_upload(
                _to_upload(document.title, document.content), level_id=level_id
            )
        except Exception as exc:
            warnings.append(f"Couldn't index '{document.title}': {exc}")
            continue
        if record.get("status") != "failed":
            created += 1
        else:
            warnings.append(
                f"Couldn't index '{document.title}': {record.get('error')} "
                "It is listed in Documents, where you can retry it."
            )

    return ApplyResponse(
        documents_created=created,
        levels_created=len(new_levels),
        questions_created=question_count,
        warnings=warnings,
    )
