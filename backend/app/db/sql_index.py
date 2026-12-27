"""Saved copies of the search index, one row per document (`search_index`).

Rows go away with their document (ON DELETE CASCADE), and a copy can't be
saved for a document that was deleted while it was being embedded.
"""

from __future__ import annotations

import time

from app.db import require


def save(document_id: str, recipe: str, chunks: str) -> None:
    require().execute(
        "INSERT INTO search_index (document_id, recipe, chunks, saved_at)"
        " VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (document_id) DO UPDATE SET recipe = excluded.recipe,"
        " chunks = excluded.chunks, saved_at = excluded.saved_at",
        (document_id, recipe, chunks, int(time.time())),
    )


def load(document_ids: list[str], recipe: str) -> dict[str, str]:
    """The copies made with this recipe, by document id."""
    if not document_ids:
        return {}
    marks = ", ".join(["%s"] * len(document_ids))
    rows = require().fetchall(
        "SELECT document_id, chunks FROM search_index"
        f" WHERE recipe = %s AND document_id IN ({marks})",
        (recipe, *document_ids),
    )
    return {row["document_id"]: row["chunks"] for row in rows}
