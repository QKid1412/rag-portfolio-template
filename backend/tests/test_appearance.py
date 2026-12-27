"""The public theme and its appearance: chosen by the owner, seen by everyone.

Covers the console's Appearance endpoints, the owner-only preview, and that
saving appearance touches nothing else.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")

from app.models.schemas import QueryResponse, SourceChunk  # noqa: E402

DEFAULTS = {
    "density": "comfortable",
    "width": "standard",
    "sidebar": "show",
    "motion": "subtle",
    "background": "ambient",
    "chat": "reading",
}


@pytest.fixture
def setup(monkeypatch, tmp_path):
    """A throwaway config and question log; answers are a fixed one."""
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
    monkeypatch.setattr(
        routes.rag_service,
        "query",
        lambda question, **_: QueryResponse(
            answer="I built the payments service.",
            sources=[SourceChunk(document_id="d1", filename="experience.md", snippet="Payments")],
            latency_ms=1,
            evidence="strong",
        ),
    )
    from app.main import app

    return TestClient(app), store, log


def owner_of(client):
    from app.security import ADMIN_COOKIE_NAME, create_admin_session

    owner = client.__class__(client.app)
    owner.cookies.set(ADMIN_COOKIE_NAME, create_admin_session())
    return owner


def visitor_of(client):
    return client.__class__(client.app)


def attrs(page: str) -> dict[str, str]:
    """The data-* attributes on the page's <html> tag."""
    import re

    tag = re.search(r"<html[^>]*>", page).group(0)
    return dict(re.findall(r'data-([a-z-]+)="([^"]*)"', tag))


def save(owner, **changes):
    body = {"skin": "classic", **changes}
    return owner.put("/api/v1/appearance", json=body)


# ------------------------------------------------------------- access ----


def test_only_the_owner_can_read_or_change_appearance(setup):
    client, _, _ = setup
    visitor = visitor_of(client)
    assert visitor.get("/api/v1/appearance").status_code in (401, 403)
    assert visitor.put("/api/v1/appearance", json={"skin": "shell"}).status_code in (401, 403)
    assert attrs(visitor.get("/").text)["skin"] == "classic"


def test_the_defaults_are_sensible(setup):
    client, _, _ = setup
    body = owner_of(client).get("/api/v1/appearance").json()
    assert body["skin"] == "classic"
    assert body["palette"] == "editorial"
    assert body["visitor_palettes"] is True
    assert body["accent"] is None
    assert {key: body[key] for key in DEFAULTS} == DEFAULTS
    page = attrs(visitor_of(client).get("/").text)
    assert {key: page[key] for key in DEFAULTS} == DEFAULTS
    assert page["preview"] == "false"


# ---------------------------------------------- the owner's choice, public --


def test_the_saved_theme_is_what_every_visitor_gets(setup):
    client, _, _ = setup
    owner = owner_of(client)
    response = save(
        owner, skin="shell", palette="amber", accent="#0a7", density="compact",
        width="wide", motion="off", visitor_palettes=False,
    )
    assert response.status_code == 200, response.text
    assert response.json()["palette"] == "amber"

    page = attrs(visitor_of(client).get("/").text)
    assert page["skin"] == "shell"
    assert page["theme"] == "amber"
    assert page["accent"] == "#0a7"
    assert page["density"] == "compact"
    assert page["width"] == "wide"
    assert page["motion"] == "off"
    assert page["color-choice"] == "false"
    assert page["preview"] == "false"

    state = visitor_of(client).get("/api/v1/portfolio/state").json()
    assert state["branding"]["skin"] == "shell"
    assert state["branding"]["appearance"]["motion"] == "off"


def test_the_url_cannot_override_the_public_theme(setup):
    client, _, _ = setup
    save(owner_of(client), skin="shell", palette="ice")
    visitor = visitor_of(client)
    page = attrs(
        visitor.get(
            "/?skin=classic&palette=midnight&color=midnight&accent=%23ff0000"
            "&density=compact&width=wide&sidebar=hide&motion=standard&background=none"
        ).text
    )
    assert page["skin"] == "shell"
    assert page["theme"] == "ice"
    assert page["accent"] == ""
    assert {key: page[key] for key in DEFAULTS} == DEFAULTS
    assert page["preview"] == "false"


def test_a_palette_from_another_theme_falls_back_to_this_themes_first(setup):
    client, _, _ = setup
    response = save(owner_of(client), skin="shell", palette="midnight")
    assert response.json()["palette"] == "phosphor"
    assert attrs(visitor_of(client).get("/").text)["theme"] == "phosphor"


# -------------------------------------------------------- invalid input --


@pytest.mark.parametrize(
    "change",
    [
        {"skin": "nope"},
        {"skin": "../admin"},
        {"density": "huge"},
        {"motion": "wild"},
        {"sidebar": "left"},
        {"chat": "speech"},
        {"accent": "red"},
        {"accent": "#12345g"},
    ],
)
def test_invalid_values_are_refused_and_nothing_is_saved(setup, change):
    client, _, _ = setup
    owner = owner_of(client)
    before = owner.get("/api/v1/appearance").json()
    assert save(owner, **change).status_code == 422
    assert owner.get("/api/v1/appearance").json() == before


def test_a_hand_edited_config_with_bad_values_falls_back_safely(setup):
    client, store, _ = setup
    owner_of(client).get("/api/v1/appearance")  # creates the file
    data = json.loads(store.path.read_text(encoding="utf-8"))
    data["branding"].update(
        skin="removed-theme",
        theme="nope",
        appearance={"density": "huge", "motion": 3, "width": "wide"},
    )
    store.path.write_text(json.dumps(data), encoding="utf-8")
    store._cache = None

    page = attrs(visitor_of(client).get("/").text)
    assert page["skin"] == "classic"
    assert page["theme"] == "editorial"
    assert page["density"] == "comfortable"
    assert page["motion"] == "subtle"
    assert page["width"] == "wide"  # the valid value survives


def test_a_config_from_before_appearance_existed_loads_with_defaults(setup):
    client, store, _ = setup
    owner_of(client).get("/api/v1/appearance")
    data = json.loads(store.path.read_text(encoding="utf-8"))
    data["branding"].pop("appearance")
    store.path.write_text(json.dumps(data), encoding="utf-8")
    store._cache = None

    body = owner_of(client).get("/api/v1/appearance").json()
    assert {key: body[key] for key in DEFAULTS} == DEFAULTS


# ----------------------------------------------------- owner's preview ---


def test_the_owner_previews_unsaved_settings_without_saving_them(setup):
    client, store, _ = setup
    owner = owner_of(client)
    saved_before = store.path.read_text(encoding="utf-8") if store.path.exists() else None
    before = owner.get("/api/v1/appearance").json()

    page = attrs(
        owner.get("/?skin=shell&palette=paper&accent=%23123abc&density=compact&motion=off").text
    )
    assert page["skin"] == "shell"
    assert page["theme"] == "paper"
    assert page["accent"] == "#123abc"
    assert page["density"] == "compact"
    assert page["motion"] == "off"
    assert page["preview"] == "true"
    # A preview shows exactly what was asked for, never a visitor's own choice.
    assert page["color-choice"] == "false"

    assert owner.get("/api/v1/appearance").json() == before
    if saved_before is not None:
        assert store.path.read_text(encoding="utf-8") == saved_before
    assert attrs(visitor_of(client).get("/").text)["skin"] == "classic"


def test_a_bad_preview_value_shows_the_saved_one(setup):
    client, _, _ = setup
    owner = owner_of(client)
    save(owner, skin="classic", density="compact", motion="off")
    page = attrs(owner.get("/?skin=classic&density=huge&motion=<b>&accent=red").text)
    assert page["density"] == "compact"
    assert page["motion"] == "off"
    assert page["accent"] == ""


def test_questions_asked_in_the_owners_preview_are_not_logged(setup):
    client, _, log = setup
    owner = owner_of(client)
    owner.post("/api/v1/query", json={"question": "Preview question?", "preview": True})
    assert log.search() == []

    # A visitor can't use the flag to keep their questions out of the log.
    visitor_of(client).post("/api/v1/query", json={"question": "Visitor question?", "preview": True})
    assert [record.question for record in log.search()] == ["Visitor question?"]


def test_only_the_owners_preview_says_what_the_model_read(setup, monkeypatch):
    from app.api import routes

    def query(question, **asked):
        # Filled in even without being asked for: the route must still hold it back.
        return QueryResponse(answer="ok", sources=[], latency_ms=1, trace={"read": ["cv.md"], "asked": "trace" in asked})

    monkeypatch.setattr(routes.rag_service, "query", query)
    client, _, _ = setup
    ask = {"question": "What do you do?", "preview": True}
    assert owner_of(client).post("/api/v1/query", json=ask).json()["trace"] == {"read": ["cv.md"], "asked": True}
    assert "trace" not in visitor_of(client).post("/api/v1/query", json=ask).json()
    for asker in (visitor_of(client), owner_of(client)):
        assert "cv.md" not in asker.post("/api/v1/query/stream", json=ask).text


# -------------------------------------------------- nothing else moves ---


def test_saving_appearance_changes_only_appearance(setup):
    client, store, _ = setup
    owner = owner_of(client)
    owner.get("/api/v1/appearance")
    before = json.loads(store.path.read_text(encoding="utf-8"))

    save(owner, skin="shell", palette="amber", density="compact", motion="standard")
    after = json.loads(store.path.read_text(encoding="utf-8"))

    for key in before:
        if key != "branding":
            assert after[key] == before[key], key
    changed = {key for key in before["branding"] if before["branding"][key] != after["branding"][key]}
    assert changed <= {"skin", "theme", "allow_visitor_colors", "accent", "appearance"}
    assert after["levels"] == before["levels"]


def test_saving_the_profile_keeps_the_theme(setup):
    client, _, _ = setup
    owner = owner_of(client)
    save(owner, skin="shell", palette="amber", accent="#0a7", motion="off", visitor_palettes=False)

    # The Profile page sends only its own fields.
    branding = owner.get("/api/v1/branding").json()["branding"]
    profile = {
        key: value
        for key, value in branding.items()
        if key not in {"skin", "theme", "allow_visitor_colors", "accent", "appearance"}
    }
    profile["site_name"] = "Renamed"
    assert owner.put("/api/v1/branding", json=profile).status_code == 200

    body = owner.get("/api/v1/appearance").json()
    assert body["skin"] == "shell"
    assert body["palette"] == "amber"
    assert body["accent"] == "#0a7"
    assert body["motion"] == "off"
    assert body["visitor_palettes"] is False
    assert owner.get("/api/v1/branding").json()["branding"]["site_name"] == "Renamed"


def test_saving_other_settings_keeps_the_theme(setup):
    client, _, _ = setup
    owner = owner_of(client)
    save(owner, skin="shell", palette="ice", density="compact")
    assert owner.put("/api/v1/settings", json={"show_sources": False}).status_code == 200
    body = owner.get("/api/v1/appearance").json()
    assert (body["skin"], body["palette"], body["density"]) == ("shell", "ice", "compact")


def test_the_message_style_is_saved_and_shown_to_visitors(setup):
    client, _, _ = setup
    owner = owner_of(client)
    assert save(owner, chat="bubbles").status_code == 200
    assert owner.get("/api/v1/appearance").json()["chat"] == "bubbles"
    assert attrs(visitor_of(client).get("/").text)["chat"] == "bubbles"


def test_themes_declare_only_the_options_they_support(setup):
    client, _, _ = setup
    skins = {skin["id"]: skin for skin in owner_of(client).get("/api/v1/appearance").json()["skins"]}
    assert "sidebar" in skins["classic"]["options"]
    assert "sidebar" not in skins["shell"]["options"]
    assert "chat" in skins["classic"]["options"]
    for skin in skins.values():
        # Motion applies to every theme, so no theme declares it.
        assert "motion" not in skin["options"]
        assert set(skin["options"]) <= {"chat", "density", "width", "sidebar", "background", "accent"}
