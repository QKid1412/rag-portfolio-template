"""The content folder: indexed at startup, idempotent, never touching uploads."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.rag.content import content_files, match_level, sync_content  # noqa: E402
from app.services.registry import DocumentRegistry  # noqa: E402

LEVELS = [
    SimpleNamespace(id="surface", name="The Surface"),
    SimpleNamespace(id="work", name="Work History"),
]


class FakeVectors:
    def __init__(self):
        self.deleted: list[str] = []
        self.present: set[str] = set()

    def delete_document(self, document_id):
        self.deleted.append(document_id)
        self.present.discard(document_id)

    def chunks_per_document(self):
        return {document_id: 1 for document_id in self.present}


class FakeIngestion:
    """Just enough of IngestionService: a real registry, no embeddings."""

    def __init__(self, upload_dir: Path, fail_on: str | None = None):
        self.registry = DocumentRegistry(upload_dir)
        self.vector_store = FakeVectors()
        self.indexed: list[str] = []
        self.fail_on = fail_on

    def _index_file(self, document_id, stored_path, stored_filename, original_name, level_id, summarize=True):
        assert summarize is False, "content files must not cost a summary call"
        if original_name == self.fail_on:
            raise ValueError("No readable text found in the uploaded document.")
        self.indexed.append(original_name)
        self.vector_store.present.add(document_id)
        return self.registry.add(
            document_id=document_id,
            filename=original_name,
            stored_filename=stored_filename,
            size_bytes=stored_path.stat().st_size,
            chunk_count=1,
            level_id=level_id,
        )

    def delete_document(self, document_id):
        record = self.registry.get(document_id)
        (settings.upload_dir / record["stored_filename"]).unlink(missing_ok=True)
        self.vector_store.delete_document(document_id)
        self.registry.remove(document_id)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(settings, "upload_dir", uploads)
    content = tmp_path / "content"
    content.mkdir()
    return content, uploads


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def by_path(ingestion):
    return {r.get("content_path"): r for r in ingestion.registry.list_documents()}


def test_files_are_found_by_folder_and_noise_is_skipped(folders):
    content, _ = folders
    write(content / "about.md", "# About")
    write(content / "README.md", "how this folder works")
    write(content / "_drafts" / "idea.md", "not yet")
    write(content / ".hidden.md", "no")
    write(content / "work" / "experience.md", "# Work")
    write(content / "work" / "photo.png", "binary")
    write(content / "work" / "deeper" / "nested.md", "too deep")

    found = [(rel, folder) for rel, _, folder in content_files(content)]
    assert found == [("about.md", None), ("work/experience.md", "work")]


def test_a_folder_matches_a_level_by_id_or_by_name():
    assert match_level("work", LEVELS) == "work"
    assert match_level("the-surface", LEVELS) == "surface"
    assert match_level("Work History", LEVELS) == "work"
    assert match_level("elsewhere", LEVELS) is None
    assert match_level(None, LEVELS) is None


def test_first_sync_indexes_everything_into_its_level(folders):
    content, uploads = folders
    write(content / "about.md", "# About")
    write(content / "work" / "experience.md", "# Work")
    ingestion = FakeIngestion(uploads)

    result = sync_content(ingestion, content, LEVELS)

    assert sorted(result.added) == ["about.md", "work/experience.md"]
    docs = by_path(ingestion)
    assert docs["about.md"]["level_id"] is None  # entry level by fallback
    assert docs["work/experience.md"]["level_id"] == "work"
    assert all(d["source"] == "content" for d in docs.values())
    assert (uploads / docs["about.md"]["stored_filename"]).exists()


def test_a_restart_with_nothing_changed_indexes_nothing(folders):
    content, uploads = folders
    write(content / "about.md", "# About")
    ingestion = FakeIngestion(uploads)
    sync_content(ingestion, content, LEVELS)
    ingestion.indexed.clear()

    result = sync_content(ingestion, content, LEVELS)

    assert result.unchanged == 1 and not result.added and not result.updated
    assert ingestion.indexed == []
    assert len(ingestion.registry.list_documents()) == 1


def test_an_unchanged_file_whose_vectors_are_gone_is_indexed_again(folders):
    """A database keeps the record across a wiped disk; the index doesn't."""
    content, uploads = folders
    write(content / "about.md", "# About")
    ingestion = FakeIngestion(uploads)
    sync_content(ingestion, content, LEVELS)
    ingestion.indexed.clear()
    ingestion.vector_store.present.clear()  # the restart lost the index

    result = sync_content(ingestion, content, LEVELS)

    assert result.updated == ["about.md"] and ingestion.indexed == ["about.md"]
    assert len(ingestion.registry.list_documents()) == 1


def test_an_edited_file_is_reindexed_keeping_the_owners_changes(folders):
    content, uploads = folders
    write(content / "about.md", "# About")
    ingestion = FakeIngestion(uploads)
    sync_content(ingestion, content, LEVELS)
    doc = by_path(ingestion)["about.md"]
    ingestion.registry.update(doc["id"], level_id="work", display_name="Who I am")

    write(content / "about.md", "# About, rewritten")
    result = sync_content(ingestion, content, LEVELS)

    assert result.updated == ["about.md"]
    assert doc["id"] in ingestion.vector_store.deleted
    after = by_path(ingestion)["about.md"]
    assert after["id"] == doc["id"]
    assert after["level_id"] == "work"
    assert after["display_name"] == "Who I am"


def test_a_deleted_file_leaves_the_index_but_uploads_stay(folders):
    content, uploads = folders
    write(content / "about.md", "# About")
    ingestion = FakeIngestion(uploads)
    sync_content(ingestion, content, LEVELS)
    ingestion.registry.add(
        document_id="upload-1", filename="cv.pdf", stored_filename="upload-1.pdf",
        size_bytes=1, chunk_count=1,
    )

    (content / "about.md").unlink()
    result = sync_content(ingestion, content, LEVELS)

    assert result.removed == ["about.md"]
    assert [d["id"] for d in ingestion.registry.list_documents()] == ["upload-1"]


def test_one_unreadable_file_does_not_stop_the_rest(folders):
    content, uploads = folders
    write(content / "a-empty.md", "   ")
    write(content / "b-good.md", "# Good")
    ingestion = FakeIngestion(uploads, fail_on="a-empty.md")

    result = sync_content(ingestion, content, LEVELS)

    assert result.failed == ["a-empty.md"]
    assert result.added == ["b-good.md"]
    assert list(by_path(ingestion)) == ["b-good.md"]
    assert sorted(p.name for p in uploads.iterdir() if p.suffix == ".md") == [
        by_path(ingestion)["b-good.md"]["stored_filename"]
    ]


def test_every_shipped_content_folder_names_a_seed_level():
    """A typo in a folder name would quietly put documents in the entry level."""
    import json

    from app.config import ROOT_DIR

    seed = json.loads((ROOT_DIR / "config" / "portfolio.json").read_text(encoding="utf-8"))
    levels = [SimpleNamespace(id=lv["id"], name=lv["name"]) for lv in seed["levels"]]
    for relative, _, folder in content_files(ROOT_DIR / "content"):
        if folder:
            assert match_level(folder, levels), f"content/{relative}: no level named {folder}"
