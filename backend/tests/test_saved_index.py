"""The search index's copy in the database, and reading it back after a
restart wiped the disk. Real Chroma, fake embeddings, SQLite (or Postgres,
see test_database.py)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db as database  # noqa: E402
from app.config import settings  # noqa: E402
from app.db.connection import DatabaseUnavailable  # noqa: E402
from app.rag import ingest as ingest_module  # noqa: E402
from app.rag import recovery, saved_index  # noqa: E402
from app.rag import vector_store as vector_module  # noqa: E402
from app.services import files as files_module  # noqa: E402
from app.services.files import LocalFiles  # noqa: E402
from test_database import db  # noqa: E402,F401 - the database fixture

ABOUT = b"# About\n\nI build data pipelines in Python.\n\n## Food\n\nHot pot, \xe7\x81\xab\xe9\x94\x85, every week.\n"


class Embedder:
    """Deterministic vectors with awkward decimals; counts what it is asked."""

    def __init__(self) -> None:
        self.embedded: list[str] = []

    def _vector(self, text: str) -> list[float]:
        codes = [ord(char) for char in text] or [1]
        return [sum(codes[i::8]) / 7.3 + 0.1 for i in range(8)]

    def embed_texts(self, texts):
        self.embedded.extend(texts)
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)


class Summarizer:
    name = "local"

    def summarize(self, text):
        return "A short summary."


@pytest.fixture
def site(db, tmp_path, monkeypatch):  # noqa: F811
    """`site.start()` is a start of the app; `wipe=True` on an empty disk."""
    embedder = Embedder()
    monkeypatch.setattr(vector_module, "get_embedding_service", lambda: embedder)
    monkeypatch.setattr(ingest_module, "get_provider", lambda: Summarizer())
    monkeypatch.setattr("app.services.ai_config.local_embeddings_installed", lambda: True)
    monkeypatch.setattr(settings, "admin_api_key", "test-owner-key-1234567890")
    files_module.set_files(LocalFiles())

    class Site:
        starts = 0

        def start(self, wipe: bool = True):
            if wipe:
                self.starts += 1
            disk = tmp_path / f"disk{self.starts}"
            monkeypatch.setattr(settings, "chroma_dir", disk / "chroma")
            monkeypatch.setattr(settings, "portfolio_dir", disk / "portfolio")
            embedder.embedded.clear()
            return ingest_module.IngestionService()

    site = Site()
    site.embedder = embedder
    site.db = db
    yield site
    files_module.set_files(None)


def upload(service, name="about.md", data=ABOUT) -> dict:
    from fastapi import UploadFile

    record = service.ingest_upload(UploadFile(io.BytesIO(data), filename=name))
    assert record["status"] == "ready", record.get("error")
    return record


def copies(site) -> list[str]:
    return [row["document_id"] for row in site.db.fetchall("SELECT document_id FROM search_index")]


def test_a_wiped_disk_is_filled_from_the_copy_without_embedding(site):
    service = site.start()
    documents = [upload(service), upload(service, "cv.md", b"# CV\n\nTen years of backend work.\n")]
    ids = [document["id"] for document in documents]
    before = service.vector_store.query("data pipelines", top_k=5, allowed_document_ids=ids)
    weights = service.vector_store.term_weights()

    service = site.start()
    assert service.vector_store.count_chunks() == 0
    assert saved_index.restore(service) == 2
    assert site.embedder.embedded == []
    assert recovery.missing_documents(service) == []
    assert not service.reindex_required() and service.index_signature()
    # The same hits, texts, headings and scores as before the restart.
    assert service.vector_store.query("data pipelines", top_k=5, allowed_document_ids=ids) == before
    assert vars(service.vector_store.term_weights()) == vars(weights)
    # Access still filters by document.
    only = service.vector_store.query("data pipelines", top_k=5, allowed_document_ids=ids[1:])
    assert {hit["document_id"] for hit in only} == {ids[1]}


def test_more_documents_than_one_batch(site):
    service = site.start()
    for number in range(saved_index.BATCH + 2):
        upload(service, f"n{number}.md", f"# Note {number}\n\nText {number}.\n".encode())
    service = site.start()
    assert saved_index.restore(service) == saved_index.BATCH + 2


def test_an_index_that_is_still_there_is_left_alone(site):
    upload(site.start())
    service = site.start(wipe=False)
    assert saved_index.restore(service) == 0
    assert service.vector_store.count_chunks() > 0


@pytest.mark.parametrize("change", ["model", "chunk size", "chunking code"])
def test_a_copy_made_another_way_is_rebuilt_and_replaced(site, monkeypatch, change):
    upload(site.start())
    if change == "model":
        monkeypatch.setattr(settings, "use_local_embeddings", False)
        monkeypatch.setattr(settings, "embedding_provider", "openai")
        monkeypatch.setattr(settings, "openai_api_key", "sk-" + "fake" * 10)
    elif change == "chunk size":
        monkeypatch.setattr(settings, "chunk_size", settings.chunk_size + 1)
    else:
        monkeypatch.setattr(saved_index, "_chunking_code", lambda: "newer")

    service = site.start()
    assert saved_index.restore(service) == 0
    assert recovery.rebuild_missing(service).rebuilt == ["about.md"]
    assert site.embedder.embedded
    service = site.start()
    assert saved_index.restore(service) == 1


@pytest.mark.parametrize("damage", ["not json", "[]", '[{"text": "half"}]', '[{"text": "x", "metadata": {}, "vector": "!!"}]'])
def test_a_damaged_copy_is_rebuilt_from_the_file(site, damage):
    good = upload(site.start(), "good.md")
    bad = upload(site.start(wipe=False), "bad.md")
    site.db.execute("UPDATE search_index SET chunks = %s WHERE document_id = %s", (damage, bad["id"]))

    service = site.start()
    assert saved_index.restore(service) == 1
    assert [record["id"] for record in recovery.missing_documents(service)] == [bad["id"]]
    assert recovery.rebuild_missing(service).rebuilt == ["bad.md"]
    assert set(service.vector_store.chunks_per_document()) == {good["id"], bad["id"]}


def test_deleting_a_document_deletes_its_copy(site):
    service = site.start()
    keep, gone = upload(service), upload(service, "private.md")
    service.delete_document(gone["id"])
    assert copies(site) == [keep["id"]]


def test_no_copy_outlives_a_document_deleted_while_embedding(site):
    service = site.start()
    record = upload(service)
    service.registry.remove(record["id"])
    assert saved_index.save(service.vector_store, record["id"]) is False
    assert copies(site) == []


def test_a_failed_document_is_not_read_back(site):
    service = site.start()
    record = upload(service)
    service.registry.update(record["id"], status="failed", error="x")
    assert saved_index.restore(site.start()) == 0


def test_an_upload_works_when_the_copy_cannot_be_saved(site, monkeypatch):
    def down(*_):
        raise DatabaseUnavailable("asleep")

    monkeypatch.setattr(saved_index.sql_index, "save", down)
    service = site.start()
    upload(service)
    assert service.vector_store.count_chunks() > 0 and copies(site) == []


def test_editing_a_document_keeps_its_copy(site):
    service = site.start()
    record = upload(service)
    service.registry.update(record["id"], display_name="About me", level_id="work")
    assert copies(site) == [record["id"]]


def test_without_a_database_nothing_is_copied(site):
    service = site.start()
    record = upload(service)
    database.reset("")
    assert saved_index.save(service.vector_store, record["id"]) is False


def test_startup_survives_a_database_that_is_down(site, monkeypatch):
    from app import main
    from app.api import routes

    def down(*_):
        raise DatabaseUnavailable("asleep")

    upload(site.start())
    service = site.start()
    monkeypatch.setattr(routes, "ingestion_service", service)
    monkeypatch.setattr(saved_index.sql_index, "load", down)
    main.restore_saved_index()
    assert service.vector_store.count_chunks() == 0


def test_startup_reads_the_copy(site, monkeypatch):
    from app import main
    from app.api import routes

    upload(site.start())
    service = site.start()
    monkeypatch.setattr(routes, "ingestion_service", service)
    main.restore_saved_index()
    assert service.vector_store.count_chunks() > 0 and site.embedder.embedded == []


def test_content_folder_documents_are_not_copied(site, tmp_path):
    from app.rag.content import sync_content

    folder = tmp_path / "content"
    folder.mkdir()
    (folder / "about.md").write_bytes(ABOUT)
    service = site.start()
    assert sync_content(service, folder, []).added == ["about.md"]
    assert copies(site) == []
