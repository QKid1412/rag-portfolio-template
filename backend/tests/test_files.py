"""Uploaded files: checks, storage (local disk or R2), upload states, retry,
delete, owner-only download, and the avatar.

R2 is replaced by an in-memory double of the few S3 calls the app makes, so
these tests need no network or bucket. The vector store and the summarizer
are doubles too: what is tested here is what happens to files and records.
"""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")
pytest.importorskip("botocore", reason="R2 support needs boto3")

from botocore.exceptions import ClientError, EndpointConnectionError  # noqa: E402

from app.services import files as files_module  # noqa: E402
from app.services.files import LocalFiles, R2Files, StorageError, check_name  # noqa: E402
from app.services.upload_checks import clean_filename  # noqa: E402

ADMIN_KEY = "test-admin-key-0123456789"
CONFIG = {
    "schema_version": 2,
    "settings": {"levels_enabled": True},
    "levels": [{"id": "pro", "name": "Professional", "order": 1, "access": "public"}],
}
TEXT = b"# About\n\nI build data pipelines and write about them.\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class FakeBody:
    def __init__(self, data: bytes) -> None:
        self.data = data

    def iter_chunks(self, size):
        for start in range(0, len(self.data), size):
            yield self.data[start : start + size]

    def close(self) -> None:
        pass


class FakeR2:
    """The S3 calls R2Files makes, kept in a dict. `down` simulates an outage."""

    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}
        self.down: set[str] = set()

    def _check(self, op: str) -> None:
        if op in self.down:
            raise EndpointConnectionError(endpoint_url="https://acct.r2.example")

    @staticmethod
    def _missing(op: str):
        return ClientError(
            {"Error": {"Code": "404", "Message": "my-bucket/documents/x not found"}}, op
        )

    def put_object(self, Bucket, Key, Body, ContentType):
        self._check("put")
        self.objects[Key] = (Body.read(), ContentType)

    def head_object(self, Bucket, Key):
        self._check("head")
        if Key not in self.objects:
            raise self._missing("HeadObject")

    def get_object(self, Bucket, Key):
        self._check("get")
        if Key not in self.objects:
            raise self._missing("GetObject")
        return {"Body": FakeBody(self.objects[Key][0])}

    def delete_object(self, Bucket, Key):
        self._check("delete")
        self.objects.pop(Key, None)

    def head_bucket(self, Bucket):
        self._check("bucket")


class FakeVectors:
    def __init__(self) -> None:
        self.documents: dict[str, int] = {}
        self.fail_next = False

    def add_chunks(self, document_id, filename, chunks):
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("embedding service said: I build data pipelines")
        self.documents[document_id] = len(chunks)
        return len(chunks)

    def delete_document(self, document_id):
        self.documents.pop(document_id, None)

    def count_chunks(self):
        return sum(self.documents.values())

    def chunks_per_document(self):
        return dict(self.documents)


class Summarizer:
    name = "local"

    def summarize(self, text):
        return "A short summary."


@pytest.fixture(params=["local", "r2"])
def env(request, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.config import settings
    from app.portfolio import store as store_module
    from app.rag import ingest as ingest_module
    from app.rag.ingest import IngestionService
    from app.services.profile import ProfileService
    from app.services.registry import DocumentRegistry

    for name in ("upload_dir", "profile_dir", "portfolio_dir"):
        (tmp_path / name).mkdir()
        monkeypatch.setattr(settings, name, tmp_path / name)
    monkeypatch.setattr(settings, "admin_api_key", ADMIN_KEY)
    monkeypatch.setattr(ingest_module, "get_provider", lambda: Summarizer())

    r2 = FakeR2()
    storage = R2Files(r2, "my-bucket") if request.param == "r2" else LocalFiles()
    files_module.set_files(storage)
    request.addfinalizer(lambda: files_module.set_files(None))

    (tmp_path / "portfolio.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    store = store_module.PortfolioStore(directory=tmp_path)
    monkeypatch.setattr(routes, "portfolio_store", store)
    monkeypatch.setattr(store_module, "_store", store)

    service = IngestionService.__new__(IngestionService)
    service.registry = DocumentRegistry(upload_dir=tmp_path / "upload_dir")
    service.vector_store = FakeVectors()
    service.files = storage
    monkeypatch.setattr(routes, "ingestion_service", service)
    monkeypatch.setattr(routes, "profile_service", ProfileService())
    from app.services.questions import QuestionLog

    monkeypatch.setattr(routes, "question_log", QuestionLog(directory=tmp_path))

    seen: dict = {}

    def fake_query(question, policy, **_):
        from app.models.schemas import QueryResponse

        seen["policy"] = policy
        return QueryResponse(answer="ok", sources=[], latency_ms=1)

    monkeypatch.setattr(routes.rag_service, "query", fake_query)
    routes.limiter.reset()
    from app.main import app

    return {
        "kind": request.param,
        "guest": TestClient(app),
        "owner": TestClient(app, headers={"X-API-Key": ADMIN_KEY}),
        "service": service,
        "r2": r2,
        "seen": seen,
        "tmp": tmp_path,
    }


def _upload(env, name="about.md", data=TEXT, media="text/markdown"):
    return env["owner"].post(
        "/api/v1/documents/upload",
        files={"file": (name, io.BytesIO(data), media)},
        data={"level_id": "pro"},
    )


def _stored(env, document) -> bytes | None:
    name = document["id"] + Path(document["filename"]).suffix
    if env["kind"] == "r2":
        entry = env["r2"].objects.get(f"documents/{name}")
        return entry[0] if entry else None
    path = env["tmp"] / "upload_dir" / name
    return path.read_bytes() if path.exists() else None


def _docx(text: str = "Hello from Word.") -> bytes:
    from docx import Document

    document = Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# ------------------------------------------------------------ names ---


@pytest.mark.parametrize(
    "name",
    ["../etc/passwd", "..\\x.md", "a/b.md", "/abs.md", "x.exe", ".md", "", "C:x.md", "a b.md"],
)
def test_stored_names_cannot_become_paths(name):
    with pytest.raises(ValueError):
        check_name("documents", name)


def test_an_unknown_kind_is_refused():
    with pytest.raises(ValueError):
        check_name("../profile", "avatar.png")


def test_owner_file_names_are_display_text_only():
    assert clean_filename("../../etc/passwd.md") == "passwd.md"
    assert clean_filename("C:\\Users\\me\\CV.pdf") == "CV.pdf"
    assert clean_filename("bad\x00\x1fname<>.txt") == "badname.txt"
    assert clean_filename("") == "document"
    long = clean_filename("x" * 500 + ".pdf")
    assert len(long) <= 120 and long.endswith(".pdf")


# ------------------------------------------------------------ uploads ---


def test_an_upload_is_stored_then_ready(env):
    response = _upload(env)
    assert response.status_code == 200, response.text
    document = response.json()["document"]
    assert document["status"] == "ready" and document["error"] is None
    assert document["chunk_count"] >= 1
    assert _stored(env, document) == TEXT
    record = env["service"].registry.get(document["id"])
    assert len(record["sha256"]) == 64 and record["content_type"].startswith("text/markdown")
    if env["kind"] == "r2":
        # With R2 nothing stays on the local disk.
        assert not any((env["tmp"] / "upload_dir").glob("*.md"))
        assert env["r2"].objects[f"documents/{document['id']}.md"][1].startswith("text/markdown")


def test_a_word_file_is_accepted(env):
    response = _upload(
        env, "cv.docx", _docx(),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    assert response.status_code == 200, response.text
    assert response.json()["document"]["status"] == "ready"


@pytest.mark.parametrize(
    "name,data,message",
    [
        ("fake.pdf", b"just text, not a pdf", "isn't a PDF"),
        ("fake.docx", b"PK not really a zip", "isn't a Word"),
        ("binary.txt", b"abc\x00def", "binary"),
        ("tool.exe", b"MZ", "Unsupported"),
        ("empty.md", b"", "empty"),
    ],
)
def test_files_that_fail_the_checks_leave_nothing_behind(env, name, data, message):
    response = _upload(env, name, data, "application/octet-stream")
    assert response.status_code == 400
    assert message in response.json()["detail"]
    assert env["service"].registry.list_documents() == []
    assert env["r2"].objects == {}
    assert [p.name for p in (env["tmp"] / "upload_dir").iterdir() if p.name != "registry.json"] == []


def test_the_size_limit_is_enforced_while_receiving(env, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "upload_max_bytes", 32)
    response = _upload(env, data=TEXT * 4)
    assert response.status_code == 400
    assert "larger than" in response.json()["detail"]
    assert env["service"].registry.list_documents() == []


def test_a_docx_that_expands_absurdly_is_refused(env):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", "<w:document/>")
        archive.writestr("word/padding.xml", "0" * 5_000_000)
    response = _upload(env, "bomb.docx", buffer.getvalue(), "application/octet-stream")
    assert response.status_code == 400
    assert "unreasonable" in response.json()["detail"]


def test_an_indexing_failure_keeps_the_file_and_can_be_retried(env):
    env["service"].vector_store.fail_next = True
    response = _upload(env)
    assert response.status_code == 200
    document = response.json()["document"]
    assert document["status"] == "failed"
    # The reason names the failure, never the document's text.
    assert document["error"] == "Couldn't index it: RuntimeError"
    assert "pipelines" not in response.text
    assert _stored(env, document) == TEXT
    assert document["id"] not in env["service"].vector_store.documents

    retried = env["owner"].post(f"/api/v1/documents/{document['id']}/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["document"]["status"] == "ready"
    assert retried.json()["document"]["error"] is None
    assert env["owner"].post(f"/api/v1/documents/{document['id']}/retry").status_code == 409


def test_a_storage_failure_is_recorded_and_says_to_upload_again(env):
    if env["kind"] == "local":
        pytest.skip("the local disk has no outage to simulate")
    env["r2"].down.add("put")
    document = _upload(env).json()["document"]
    assert document["status"] == "failed"
    assert document["error"].startswith("Couldn't store the file: Can't reach file storage")
    assert "acct" not in document["error"]

    env["r2"].down.clear()
    retried = env["owner"].post(f"/api/v1/documents/{document['id']}/retry").json()
    assert retried["document"]["status"] == "failed"
    assert "upload it again" in retried["document"]["error"]


def test_documents_that_are_not_ready_are_never_searchable(env):
    ready = _upload(env).json()["document"]
    env["service"].vector_store.fail_next = True
    failed = _upload(env, "notes.md").json()["document"]
    assert failed["status"] == "failed"

    response = env["guest"].post("/api/v1/query", json={"question": "hi"})
    assert response.status_code == 200
    allowed = set(env["seen"]["policy"].allowed_document_ids)
    assert ready["id"] in allowed and failed["id"] not in allowed

    state = env["guest"].get("/api/v1/portfolio/state").json()
    assert {t["id"]: t["document_count"] for t in state["levels"]}["pro"] == 1


def test_a_restart_marks_half_finished_uploads_failed(env):
    registry = env["service"].registry
    registry.add("d-stuck", "stuck.md", "d-stuck.md", 5, 0, status="processing")
    registry.add("d-done", "done.md", "d-done.md", 5, 1)
    assert env["service"].recover_interrupted() == 1
    assert registry.get("d-stuck")["status"] == "failed"
    assert "restart" in registry.get("d-stuck")["error"]
    assert registry.get("d-done")["status"] == "ready"


def test_records_written_before_upload_states_read_as_ready(tmp_path):
    from app.services.registry import DocumentRegistry

    (tmp_path / "registry.json").write_text(
        json.dumps({"documents": {"d1": {"id": "d1", "filename": "a.md", "status": "indexed"}}}),
        encoding="utf-8",
    )
    assert DocumentRegistry(upload_dir=tmp_path).get("d1")["status"] == "ready"


# ------------------------------------------------------------ delete ---


def test_delete_removes_the_file_the_vectors_and_the_record(env):
    document = _upload(env).json()["document"]
    assert env["owner"].delete(f"/api/v1/documents/{document['id']}").status_code == 200
    assert _stored(env, document) is None
    assert document["id"] not in env["service"].vector_store.documents
    assert env["service"].registry.get(document["id"]) is None


def test_if_storage_cannot_delete_nothing_is_removed(env):
    if env["kind"] == "local":
        pytest.skip("the local disk has no outage to simulate")
    document = _upload(env).json()["document"]
    env["r2"].down.add("delete")
    response = env["owner"].delete(f"/api/v1/documents/{document['id']}")
    assert response.status_code == 502
    assert "Nothing was removed" in response.json()["detail"]
    assert env["service"].registry.get(document["id"]) is not None
    assert document["id"] in env["service"].vector_store.documents
    assert _stored(env, document) == TEXT


# ------------------------------------------------------------ download ---


def test_only_the_owner_can_download_the_original(env):
    document = _upload(env, "Résumé 2026.md").json()["document"]
    url = f"/api/v1/documents/{document['id']}/file"

    assert env["guest"].get(url).status_code == 401
    response = env["owner"].get(url)
    assert response.status_code == 200
    assert response.content == TEXT
    disposition = response.headers["content-disposition"]
    assert disposition.startswith("attachment;")
    assert "filename*=UTF-8''R%C3%A9sum%C3%A9%202026.md" in disposition
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert env["owner"].get("/api/v1/documents/nope/file").status_code == 404


def test_a_missing_original_is_a_404_not_an_error(env):
    document = _upload(env).json()["document"]
    env["service"].files.delete("documents", f"{document['id']}.md")
    assert env["owner"].get(f"/api/v1/documents/{document['id']}/file").status_code == 404


# ------------------------------------------------------------ avatar ---


def test_the_avatar_lives_in_file_storage_and_survives_losing_profile_json(env):
    from app.api import routes
    from app.services.profile import ProfileService

    response = env["owner"].post(
        "/api/v1/profile/avatar", files={"file": ("me.png", io.BytesIO(PNG), "image/png")}
    )
    assert response.status_code == 200, response.text
    assert response.json()["avatar_url"] == "/api/v1/profile/avatar"
    served = env["guest"].get("/api/v1/profile/avatar")
    assert served.status_code == 200 and served.content == PNG
    assert served.headers["content-type"] == "image/png"

    # A restart on a host that wipes its disk: profile.json is gone.
    (env["tmp"] / "profile_dir" / "profile.json").unlink()
    routes.profile_service = ProfileService()
    if env["kind"] == "r2":
        assert "profile/avatar.png" in env["r2"].objects
        assert env["guest"].get("/api/v1/profile/avatar").content == PNG

    assert env["owner"].delete("/api/v1/profile/avatar").status_code == 204
    assert env["guest"].get("/api/v1/profile/avatar").status_code == 404
    assert not any(key.startswith("profile/") for key in env["r2"].objects)


def test_an_avatar_must_be_the_image_it_claims_to_be(env):
    response = env["owner"].post(
        "/api/v1/profile/avatar",
        files={"file": ("me.png", io.BytesIO(b"<svg onload=alert(1)>"), "image/png")},
    )
    assert response.status_code == 400
    assert env["guest"].get("/api/v1/profile/avatar").status_code == 404


# ------------------------------------------------------------ health and settings ---


def test_health_reports_where_files_live_and_an_unreachable_bucket(env):
    health = env["guest"].get("/api/v1/health").json()
    assert health["files"] == env["kind"]
    if env["kind"] == "r2":
        files_module.set_files(env["service"].files)  # reset the cached ping
        env["r2"].down.add("bucket")
        health = env["guest"].get("/api/v1/health").json()
        assert "File storage (R2) can't be reached." in health["problems"]
        assert health["status"] != "unavailable"  # answers still work


def test_health_says_when_a_document_failed(env):
    env["service"].vector_store.fail_next = True
    _upload(env)
    problems = env["guest"].get("/api/v1/health").json()["problems"]
    assert any("couldn't be indexed" in p for p in problems)


def test_partial_r2_settings_are_reported_not_silently_ignored(monkeypatch):
    from app.config import settings

    for name in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key",
                 "r2_bucket_name", "r2_endpoint_url"):
        monkeypatch.setattr(settings, name, "")
    assert files_module.r2_settings_state() == "off"
    monkeypatch.setattr(settings, "r2_bucket_name", "portfolio")
    assert files_module.r2_settings_state() == "partial"
    assert "partly configured" in files_module.status()["problem"]
    for name in ("r2_account_id", "r2_access_key_id", "r2_secret_access_key"):
        monkeypatch.setattr(settings, name, "x")
    assert files_module.r2_settings_state() == "on"


def test_storage_errors_never_carry_the_bucket_or_key():
    r2 = FakeR2()
    storage = R2Files(r2, "my-bucket")
    r2.down.add("get")
    with pytest.raises(StorageError) as caught:
        storage.iter_bytes("documents", "d1.md")
    assert "my-bucket" not in str(caught.value) and "acct" not in str(caught.value)


# ------------------------------------------------------------ copy to R2 ---


def test_copying_local_files_to_r2_is_a_dry_run_first_and_never_overwrites(
    tmp_path, capsys, monkeypatch
):
    data = tmp_path / "data"
    (data / "uploads").mkdir(parents=True)
    (data / "profile").mkdir()
    (data / "uploads" / "d1.md").write_bytes(b"one")
    (data / "uploads" / "d2.md").write_bytes(b"two, local")
    (data / "uploads" / "c-x.md").write_bytes(b"from git")
    (data / "profile" / "avatar.png").write_bytes(PNG)
    (data / "uploads" / "registry.json").write_text(json.dumps({"documents": {
        "d1": {"id": "d1", "filename": "one.md", "stored_filename": "d1.md"},
        "d2": {"id": "d2", "filename": "two.md", "stored_filename": "d2.md"},
        "d3": {"id": "d3", "filename": "gone.md", "stored_filename": "d3.md"},
        "c-x": {"id": "c-x", "filename": "x.md", "stored_filename": "c-x.md", "source": "content"},
        "evil": {"id": "evil", "stored_filename": "../../secret.md"},
    }}), encoding="utf-8")

    r2 = FakeR2()
    storage = R2Files(r2, "bucket")
    r2.objects["documents/d2.md"] = (b"two, already in R2", "text/markdown")

    todo, notes = files_module.plan_copy(data, storage)
    assert sorted(f"{kind}/{name}" for kind, name, _ in todo) == ["documents/d1.md", "profile/avatar.png"]
    assert any("Already in the bucket: two.md" in n for n in notes)
    assert any("Missing locally" in n for n in notes)
    assert any("unexpected file name" in n for n in notes)

    files_module.set_files(storage)
    monkeypatch.setattr(files_module, "r2_settings_state", lambda: "on")
    try:
        files_module.main(["copy-to-r2", "--from", str(data)])
        assert set(r2.objects) == {"documents/d2.md"}  # a dry run writes nothing
        files_module.main(["copy-to-r2", "--from", str(data), "--apply"])
    finally:
        files_module.set_files(None)
    assert r2.objects["documents/d1.md"][0] == b"one"
    assert r2.objects["documents/d2.md"][0] == b"two, already in R2"
    assert r2.objects["profile/avatar.png"][1] == "image/png"
    assert (data / "uploads" / "d1.md").read_bytes() == b"one"  # local files untouched
    assert "Copied 2 file(s)" in capsys.readouterr().out


# ------------------------------------------------------------ recovery ---


@pytest.fixture
def embeddings_available(monkeypatch):
    monkeypatch.setattr("app.services.ai_config.local_embeddings_installed", lambda: True)


def _restart_wipes_the_index(env):
    env["service"].vector_store.documents.clear()


def test_a_wiped_index_is_reported_and_rebuilt_from_stored_files(env, embeddings_available):
    first = _upload(env).json()["document"]
    second = _upload(env, "cv.md", b"# CV\n\nTen years of backend work.\n").json()["document"]
    _restart_wipes_the_index(env)

    status = env["owner"].get("/api/v1/admin/index").json()
    assert sorted(status["missing"]) == sorted([first["id"], second["id"]])
    assert status["blocked"] is None
    problems = env["guest"].get("/api/v1/health").json()["problems"]
    assert any("2 documents are missing from the search index" in p for p in problems)
    assert env["guest"].get("/api/v1/admin/index").status_code == 401
    assert env["guest"].post("/api/v1/admin/index/rebuild").status_code == 401

    result = env["owner"].post("/api/v1/admin/index/rebuild")
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["total"] == 2 and len(body["rebuilt"]) == 2 and body["missing"] == []
    assert set(env["service"].vector_store.documents) == {first["id"], second["id"]}
    assert env["guest"].get("/api/v1/health").json()["status"] == "ok"


def test_a_missing_original_is_marked_failed_not_silently_dropped(env, embeddings_available):
    from app.rag import recovery

    document = _upload(env).json()["document"]
    _restart_wipes_the_index(env)
    env["service"].files.delete("documents", f"{document['id']}.md")

    state = recovery.rebuild_missing(env["service"])
    assert state.missing_files == ["about.md"]
    record = env["service"].registry.get(document["id"])
    assert record["status"] == "failed" and "Upload it again" in record["error"]


def test_an_unreachable_bucket_leaves_documents_ready_for_the_next_run(env, embeddings_available):
    from app.rag import recovery

    if env["kind"] == "local":
        pytest.skip("the local disk has no outage to simulate")
    document = _upload(env).json()["document"]
    _restart_wipes_the_index(env)
    env["r2"].down.add("get")

    state = recovery.rebuild_missing(env["service"])
    assert state.errors and "acct" not in state.errors[0]
    assert env["service"].registry.get(document["id"])["status"] == "ready"
    assert recovery.missing_documents(env["service"])  # tried again next time

    env["r2"].down.clear()
    assert recovery.rebuild_missing(env["service"]).rebuilt == ["about.md"]


def test_no_rebuild_into_an_index_from_another_embedding_model(env, embeddings_available, monkeypatch):
    _upload(env)
    _restart_wipes_the_index(env)
    monkeypatch.setattr(env["service"], "reindex_required", lambda: True)
    response = env["owner"].post("/api/v1/admin/index/rebuild")
    assert response.status_code == 409
    assert "different embedding model" in response.json()["detail"]
    assert env["service"].vector_store.documents == {}


def test_startup_rebuilds_in_the_background(env, embeddings_available):
    from app.rag import recovery

    document = _upload(env).json()["document"]
    assert recovery.start_in_background(env["service"]) is None  # nothing missing
    _restart_wipes_the_index(env)
    thread = recovery.start_in_background(env["service"])
    assert thread is not None
    thread.join(timeout=10)
    assert document["id"] in env["service"].vector_store.documents
