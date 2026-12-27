"""Citations switch and installed themes ("skins"), over HTTP."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")

from app.models.schemas import QueryResponse, SourceChunk  # noqa: E402
from app.services import skins as skin_service  # noqa: E402


@pytest.fixture
def client(monkeypatch, tmp_path):
    """Throwaway config and log; the RAG answer is a fixed one with a source."""
    from fastapi.testclient import TestClient

    from app.api import routes
    from app.config import settings
    from app.portfolio.store import get_store
    from app.services.questions import QuestionLog

    monkeypatch.setattr(settings, "admin_api_key", "test-admin-key-0123456789")
    store = get_store()
    monkeypatch.setattr(store, "path", tmp_path / "portfolio.json")
    monkeypatch.setattr(store, "_cache", None)
    log = QuestionLog(directory=tmp_path)
    monkeypatch.setattr(routes, "question_log", log)
    monkeypatch.setattr(settings, "log_visitor_questions", True)

    def fake_query(question, **_):
        return QueryResponse(
            answer="I built the payments service.",
            sources=[SourceChunk(document_id="d1", filename="experience.md", snippet="Payments")],
            latency_ms=1,
            evidence="strong",
        )

    monkeypatch.setattr(routes.rag_service, "query", fake_query)
    from app.main import app

    test_client = TestClient(app)
    return test_client


def as_owner(client):
    from app.security import ADMIN_COOKIE_NAME, create_admin_session

    client.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    return client


def ask(client):
    return client.post("/api/v1/query", json={"question": "What did you build?"}).json()


# ------------------------------------------------------------- sources ---


def test_sources_are_sent_by_default(client):
    assert ask(client)["sources"][0]["filename"] == "experience.md"
    assert client.get("/api/v1/portfolio/state").json()["show_sources"] is True


def test_turning_sources_off_stops_the_server_sending_them(client):
    owner = as_owner(client)
    assert owner.put("/api/v1/settings", json={"show_sources": False}).status_code == 200

    visitor = client.__class__(client.app)
    body = ask(visitor)
    assert body["answer"] == "I built the payments service."
    assert body["sources"] == []
    assert "experience.md" not in str(body)
    assert visitor.get("/api/v1/portfolio/state").json()["show_sources"] is False


def test_the_owners_log_still_records_which_documents_answered(client):
    as_owner(client).put("/api/v1/settings", json={"show_sources": False})
    ask(client)
    entry = as_owner(client).get("/api/v1/admin/questions").json()["questions"][0]
    assert entry["document_ids"] == ["d1"]


def test_a_settings_change_leaves_the_other_switch_alone(client):
    owner = as_owner(client)
    owner.put("/api/v1/settings", json={"show_sources": False})
    owner.put("/api/v1/settings", json={"levels_enabled": False})
    settings = owner.get("/api/v1/settings").json()["settings"]
    assert {k: settings[k] for k in ("levels_enabled", "show_sources")} == {
        "levels_enabled": False, "show_sources": False,
    }


def test_local_answers_name_no_other_files_when_sources_are_off():
    from app.llm.base import GenerationContext
    from app.llm.local_provider import LocalProvider
    from app.llm.base import Passage

    passages = [
        Passage(document_id=f"d{i}", filename=f"file{i}.md", text="I led the payments rewrite in 2024.",
                score=0.9, level_id=None, level_name=None)
        for i in range(2)
    ]
    provider = LocalProvider()
    named = provider.generate_answer("payments?", passages, GenerationContext()).text
    hidden = provider.generate_answer("payments?", passages, GenerationContext(name_documents=False)).text
    assert "file1.md" in named
    assert "file1.md" not in hidden


# --------------------------------------------------------------- skins ---


def test_installed_skins_are_listed_with_the_default_first(client):
    skins = client.get("/api/v1/skins").json()
    ids = [skin["id"] for skin in skins]
    assert ids[0] == "classic"
    assert "shell" in ids
    assert "interview" in ids
    interview = next(skin for skin in skins if skin["id"] == "interview")
    assert [color["id"] for color in interview["colors"]] == ["newsprint", "riso", "noir"]
    assert client.get("/api/v1/portfolio/state").json()["skins"] == skins


def test_the_owner_can_only_choose_an_installed_skin(client):
    owner = as_owner(client)
    branding = owner.get("/api/v1/branding").json()["branding"]

    for bad in ("nope", "../../etc", "Classic"):
        branding["skin"] = bad
        assert owner.put("/api/v1/branding", json=branding).status_code == 422

    branding["skin"] = "shell"
    assert owner.put("/api/v1/branding", json=branding).status_code == 200
    page = client.__class__(client.app).get("/").text
    assert 'data-skin="shell"' in page


def visitor(client):
    """A fresh client with no owner session."""
    return client.__class__(client.app)


def test_a_visitor_cannot_choose_the_skin(client):
    page = visitor(client).get("/?skin=shell").text
    assert 'data-skin="classic"' in page


def test_the_owner_can_preview_any_skin_and_colour(client):
    owner = as_owner(client)
    page = owner.get("/?skin=shell&color=amber").text
    assert 'data-skin="shell"' in page
    assert 'data-theme="amber"' in page
    # A preview shows exactly what was asked for, not a saved visitor choice.
    assert 'data-color-choice="false"' in page
    # A colour the skin doesn't offer falls back to its first.
    assert 'data-theme="phosphor"' in owner.get("/?skin=shell&color=midnight").text


def test_a_visitor_colour_preview_is_ignored(client):
    page = visitor(client).get("/?color=midnight").text
    assert 'data-theme="editorial"' in page


def test_the_page_lists_the_skins_colours_for_the_visitor(client):
    page = visitor(client).get("/").text
    assert 'data-colors="editorial minimal midnight playful terminal"' in page
    assert 'data-color-choice="true"' in page


def test_the_owner_can_fix_the_colours(client):
    owner = as_owner(client)
    branding = owner.get("/api/v1/branding").json()["branding"]
    branding["allow_visitor_colors"] = False
    owner.put("/api/v1/branding", json=branding)
    assert 'data-color-choice="false"' in visitor(client).get("/").text


def test_saving_a_skin_keeps_the_colour_consistent(client):
    owner = as_owner(client)
    branding = owner.get("/api/v1/branding").json()["branding"]
    branding.update(skin="shell", theme="midnight")
    saved = owner.put("/api/v1/branding", json=branding).json()["branding"]
    assert saved["theme"] == "phosphor"

    branding.update(theme="paper")
    saved = owner.put("/api/v1/branding", json=branding).json()["branding"]
    assert saved["theme"] == "paper"
    assert 'data-theme="paper"' in visitor(client).get("/").text


def test_an_old_visitor_theme_switch_becomes_the_colour_switch():
    from app.portfolio.store import _migrate

    data = _migrate({"branding": {"allow_visitor_theme": False, "theme": "dark"}})
    assert data["branding"] == {"allow_visitor_colors": False, "theme": "midnight"}


def test_an_unknown_or_hostile_skin_in_the_url_is_ignored(client):
    owner = as_owner(client)
    for value in ("nope", "../admin", "<script>"):
        page = owner.get("/", params={"skin": value, "color": value}).text
        assert 'data-skin="classic"' in page
        assert "<script>\"" not in page


def test_a_deleted_skin_falls_back_to_the_default(tmp_path):
    assert skin_service.resolve_skin("gone", tmp_path) == "classic"


def test_a_skin_folder_needs_a_valid_name_and_a_skin_js(tmp_path):
    (tmp_path / "good").mkdir()
    (tmp_path / "good" / "skin.js").write_text("export function mount() {}")
    (tmp_path / "good" / "skin.json").write_text('{"name": "Good one"}')
    (tmp_path / "no-js").mkdir()
    (tmp_path / "Bad_Name").mkdir()
    (tmp_path / "Bad_Name" / "skin.js").write_text("")

    skins = skin_service.list_skins(tmp_path)
    assert [(s.id, s.name, s.colors) for s in skins] == [("good", "Good one", [])]


def test_malformed_colour_schemes_are_skipped(tmp_path):
    import json

    (tmp_path / "paper").mkdir()
    (tmp_path / "paper" / "skin.js").write_text("export function mount() {}")
    colors = [
        {"id": "light", "name": "Light", "swatch": "#123456"},
        {"id": "light", "name": "Duplicate"},
        {"id": "Bad Id"},
        {"id": "dark", "swatch": "red; background:url(x)"},
        "not an object",
    ]
    (tmp_path / "paper" / "skin.json").write_text(json.dumps({"colors": colors}))

    skin = skin_service.skin_info("paper", tmp_path)
    assert [(c.id, c.name, c.swatch) for c in skin.colors] == [
        ("light", "Light", "#123456"),
        ("dark", "Dark", ""),
    ]
    assert skin_service.resolve_color(skin, "dark") == "dark"
    assert skin_service.resolve_color(skin, "gone") == "light"


def test_every_installed_skin_has_a_valid_manifest():
    for skin in skin_service.list_skins():
        manifest = skin_service.SKINS_DIR / skin.id / "skin.json"
        assert manifest.is_file(), skin.id
        assert skin.description, skin.id
        for file in ("skin.js", "skin.css"):
            assert (skin_service.SKINS_DIR / skin.id / file).is_file(), (skin.id, file)
