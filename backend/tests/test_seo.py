"""What crawlers are given: the head of the page, its summary for readers
without JavaScript, robots.txt, sitemap.xml and llms.txt.

The central rule is the product's own: nothing from a tier that has to be
opened, by answering or by invitation, may reach anything a crawler reads.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

pytest.importorskip("httpx", reason="fastapi.testclient needs httpx")

from app.portfolio.models import PortfolioConfig  # noqa: E402

SITE = "https://ada.example"
CRAWLER_PATHS = ("/", "/llms.txt", "/robots.txt", "/sitemap.xml")

CONFIG = {
    "schema_version": 2,
    "settings": {
        "levels_enabled": True,
        "quick_intro": {"show": True, "title": "In 30 seconds",
                        "items": [{"label": "Now", "text": "Teaching the cello in Springfield."}]},
    },
    "branding": {
        "site_name": "Ada's Studio",
        "tagline": "A portfolio you can ask questions.",
        "intro": "Ask about my teaching.",
        "suggested_questions": ["Who do you teach?"],
    },
    "owner": {"name": "Ada Park", "headline": "Music teacher", "bio": "I teach the cello to adults."},
    "footer": {
        "show": True,
        "contacts": [
            {"id": "site", "label": "Recordings", "kind": "url", "value": "https://recordings.example/ada"},
            {"id": "mail", "label": "Email", "kind": "email", "value": "ada@mail.example"},
            {"id": "off", "label": "Old page", "kind": "url", "value": "https://old.example/hidden-link",
             "enabled": False},
        ],
    },
    "levels": [
        {"id": "pro", "name": "Professional", "description": "Lessons and concerts.", "order": 1,
         "access": "public", "suggested_questions": ["Where do you perform?"]},
        {"id": "personal", "name": "Beyond-work-tier", "subtitle": "challenge-subtitle",
         "description": "challenge-description", "order": 2, "access": "challenge",
         "suggested_questions": ["challenge-starter"],
         "challenges": [{"id": "p1", "type": "yes_no", "prompt": "challenge-prompt",
                         "expected": "yes", "hint": "challenge-hint"}]},
        {"id": "inner", "name": "Inner-circle-tier", "description": "invitation-description",
         "order": 3, "access": "invitation", "suggested_questions": ["invitation-starter"]},
        {"id": "shelved", "name": "Shelved-tier", "description": "disabled-description",
         "order": 4, "access": "public", "enabled": False, "suggested_questions": ["disabled-starter"]},
    ],
}

NEVER_PUBLIC = (
    "Beyond-work-tier", "challenge-subtitle", "challenge-description", "challenge-starter",
    "challenge-prompt", "challenge-hint",
    "Inner-circle-tier", "invitation-description", "invitation-starter",
    "Shelved-tier", "disabled-description", "disabled-starter",
    "hidden-link", "ada@mail.example",
)


@pytest.fixture
def site(monkeypatch, tmp_path):
    """A client for a throwaway portfolio; `site.save(config)` replaces it."""
    from fastapi.testclient import TestClient

    from app.config import settings
    from app.main import app
    from app.portfolio.store import get_store

    store = get_store()
    monkeypatch.setattr(store, "path", tmp_path / "portfolio.json")
    monkeypatch.setattr(store, "_cache", None)
    monkeypatch.setattr(settings, "site_url", SITE)
    monkeypatch.setattr(settings, "site_language", "en")
    monkeypatch.setattr(settings, "render_external_url", "")
    monkeypatch.setattr(settings, "admin_cookie_secure", False)
    client = TestClient(app)
    client.save = lambda data: store.save(PortfolioConfig.model_validate(data))
    client.save(CONFIG)
    return client


def structured(page: str) -> list[dict]:
    block = re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.DOTALL)
    return json.loads(block.group(1))["@graph"] if block else []


def summary(page: str) -> str:
    return re.search(r"<noscript>(.*?)</noscript>", page, re.DOTALL).group(1)


# ------------------------------------------------------------ privacy ---


def test_nothing_from_a_tier_that_has_to_be_opened_reaches_a_crawler(site):
    for path in CRAWLER_PATHS:
        body = site.get(path).text
        for private in NEVER_PUBLIC:
            assert private not in body, f"{path} shows {private}"


def test_a_tier_leaks_the_moment_it_is_made_public(site):
    """The check above would pass on an empty page; this shows it can fail."""
    opened = json.loads(json.dumps(CONFIG))
    opened["levels"][2].update(access="public")
    site.save(opened)
    assert "invitation-description" in site.get("/llms.txt").text
    assert "invitation-starter" in summary(site.get("/").text)


def test_knowledge_mode_publishes_no_more_to_crawlers(site):
    site.save({**CONFIG, "settings": {**CONFIG["settings"], "levels_enabled": False}})
    for path in CRAWLER_PATHS:
        body = site.get(path).text
        assert not any(private in body for private in NEVER_PUBLIC)


def test_contacts_of_a_hidden_footer_and_a_hidden_intro_stay_out(site):
    hidden = json.loads(json.dumps(CONFIG))
    hidden["footer"]["show"] = False
    hidden["settings"]["quick_intro"]["show"] = False
    site.save(hidden)
    for path in ("/", "/llms.txt"):
        body = site.get(path).text
        assert "recordings.example" not in body
        assert "Teaching the cello" not in body


def test_the_crawler_files_read_no_documents():
    """Documents carry the closed tiers' text; these modules never open them."""
    source = (Path(__file__).resolve().parents[1] / "app" / "seo.py").read_text(encoding="utf-8")
    for name in ("registry", "vector_store", "ingest", "invitation_store", "progress"):
        assert name not in source


# --------------------------------------------------------------- head ---


def test_the_head_names_the_public_address(site):
    page = site.get("/").text
    assert f'<link rel="canonical" href="{SITE}/" />' in page
    assert f'<meta property="og:url" content="{SITE}/" />' in page
    assert '<meta property="og:site_name" content="Ada&#x27;s Studio" />' in page
    assert '<html lang="en"' in page
    assert not re.search(r"\{\{\w+\}\}", page)


def test_the_page_language_is_the_owners_choice(site, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "site_language", "zh")
    site.save({**CONFIG, "owner": {"name": "Ada Park", "headline": "Music teacher | 音乐老师"}})
    page = site.get("/").text
    assert '<html lang="zh-CN"' in page
    assert "音乐老师" in summary(page) and "Music teacher" not in summary(page)


def test_structured_data_describes_the_owner_from_public_settings_only(site):
    graph = {node["@type"]: node for node in structured(site.get("/").text)}
    assert set(graph) == {"WebSite", "ProfilePage", "Person"}
    person = graph["Person"]
    assert person["name"] == "Ada Park" and person["description"] == "Music teacher"
    assert person["sameAs"] == ["https://recordings.example/ada"]
    assert "image" not in person and "email" not in person
    assert graph["ProfilePage"]["mainEntity"] == {"@id": person["@id"]}
    assert graph["WebSite"]["url"] == f"{SITE}/"


def test_an_unnamed_owner_is_not_described_as_a_person(site):
    site.save({**CONFIG, "owner": {}})
    assert [node["@type"] for node in structured(site.get("/").text)] == ["WebSite"]


def test_owner_text_cannot_close_the_script_or_add_markup(site):
    site.save({**CONFIG, "owner": {"name": "Ada </script><script>alert(1)</script>", "bio": "<b>bold</b>"}})
    page = site.get("/").text
    assert page.count("</script>") == 3  # the page's own two, and the structured data
    assert structured(page)[-1]["name"] == "Ada </script><script>alert(1)</script>"
    assert "&lt;b&gt;bold&lt;/b&gt;" in summary(page)


def test_readers_without_javascript_get_the_public_profile(site):
    text = summary(site.get("/").text)
    assert "<h1>Ada Park</h1>" in text
    for shown in ("Music teacher", "I teach the cello to adults.", "Teaching the cello in Springfield.",
                  "Who do you teach?", "Where do you perform?", "Lessons and concerts.",
                  'href="https://recordings.example/ada"'):
        assert shown in text


# -------------------------------------------------------------- files ---


def test_robots_lets_every_crawler_in_and_keeps_them_off_the_api(site):
    robots = site.get("/robots.txt").text
    lines = robots.splitlines()
    assert lines.count("User-agent: *") == 1 and robots.count("User-agent:") == 1
    assert "Allow: /" in lines and "Disallow: /" not in lines
    assert "Disallow: /api/" in lines and "Disallow: /admin" in lines
    assert f"Sitemap: {SITE}/sitemap.xml" in lines


def test_the_sitemap_lists_the_one_public_page(site):
    response = site.get("/sitemap.xml")
    assert response.headers["content-type"].startswith("application/xml")
    assert re.findall(r"<loc>(.*?)</loc>", response.text) == [f"{SITE}/"]


def test_llms_txt_is_the_public_profile_as_markdown(site):
    response = site.get("/llms.txt")
    assert response.headers["content-type"].startswith("text/markdown")
    text = response.text
    assert text.startswith("# Ada Park\n\n> Music teacher\n")
    for shown in ("I teach the cello to adults.", "- Now: Teaching the cello in Springfield.",
                  "## Professional", "- Who do you teach?", f"- [Ask a question]({SITE}/)",
                  "- [Recordings](https://recordings.example/ada)"):
        assert shown in text


# ------------------------------------------------------ the site's address ---


def test_a_deployed_site_without_its_address_names_none(site, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "site_url", "")
    monkeypatch.setattr(settings, "admin_cookie_secure", True)
    page = site.get("/").text
    assert 'rel="canonical"' not in page and "og:url" not in page and not structured(page)
    assert site.get("/sitemap.xml").status_code == 404
    assert "Sitemap:" not in site.get("/robots.txt").text
    assert "Ask a question" not in site.get("/llms.txt").text
    assert not re.search(r"\{\{\w+\}\}", page)


def test_a_deployed_site_without_its_address_says_so_at_startup(monkeypatch, caplog):
    from app import main
    from app.config import settings

    monkeypatch.setattr(settings, "site_url", "")
    monkeypatch.setattr(settings, "render_external_url", "")
    monkeypatch.setattr(settings, "admin_cookie_secure", True)
    with caplog.at_level("WARNING", logger="uvicorn.error"):
        main.warn_about_insecure_config()
    assert "SITE_URL is not set" in caplog.text


@pytest.mark.parametrize(
    ("site_url", "render_url", "expected"),
    [
        ("https://www.example.com/", "https://x.onrender.com", "https://www.example.com"),
        ("", "https://x.onrender.com", "https://x.onrender.com"),
        ("www.example.com", "", ""),
        ("https://www.example.com/portfolio", "", ""),
        ("", "", ""),
    ],
)
def test_the_public_address_is_site_url_then_renders_own(monkeypatch, site_url, render_url, expected):
    from app.config import settings

    monkeypatch.setattr(settings, "site_url", site_url)
    monkeypatch.setattr(settings, "render_external_url", render_url)
    assert settings.public_url == expected


def test_on_a_laptop_the_address_is_the_one_being_asked(site, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "site_url", "")
    assert '<link rel="canonical" href="http://testserver/" />' in site.get("/").text
