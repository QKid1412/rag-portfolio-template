"""Questions offered after an answer, and what a shared link shows."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm.base import Answer, GenerationContext  # noqa: E402
from app.llm.prompts import conversation, parse_answer, system_prompt  # noqa: E402
from app.rag.conversation import Turn  # noqa: E402
from app.rag.related import related_questions  # noqa: E402
from test_rag_quality import Recorder, ask, hit  # noqa: E402

ASKED = "How do you test your code?"
TESTS = hit("I write the failing test first.", "open-doc", 0.9, ASKED)
REVIEW = hit("Behaviour first.", "open-doc", 0.7, "How do you review code?")
RELEASE = hit("Roll it back.", "open-doc", 0.6, "What do you do when a release goes wrong?")
LOCKED = hit("Secret habits.", "deep-doc", 0.8, "What do you test in secret?")


def test_the_headings_near_the_question_are_offered(monkeypatch):
    model = Recorder(name="openai", answer=Answer(text="Test first.", cited=[0]))
    reply, _, _ = ask(ASKED, [TESTS, REVIEW, RELEASE], monkeypatch, provider=model)
    assert reply.related == [REVIEW["section"], RELEASE["section"]]


def test_a_closed_tier_is_never_hinted_at(monkeypatch):
    model = Recorder(name="openai", answer=Answer(text="Test first.", cited=[0]))
    reply, _, _ = ask(ASKED, [TESTS, LOCKED, REVIEW], monkeypatch, provider=model)
    assert "secret" not in str(reply.related).lower()


def test_nothing_is_offered_twice_or_that_was_already_asked():
    history = [Turn(role="user", content="how do you review code")]
    again = {**RELEASE, "score": 0.5}
    assert related_questions(ASKED, [TESTS, REVIEW, RELEASE, again], set(), history) == [RELEASE["section"]]


@pytest.mark.parametrize(
    "heading", ["Testing", "", "What is your salary?", "How can I contact you?", "Why? " * 40 + "Why?"]
)
def test_only_questions_with_an_answer_here(heading):
    assert related_questions(ASKED, [hit("Text.", "open-doc", 0.8, heading)], set(), None) == []


def test_three_at_most():
    names = ["Do you cook rice?", "Where did you study?", "Which book is best?", "When do you sleep?", "Who taught you chess?"]
    hits = [hit("Text.", "open-doc", 0.9 - i / 10, name) for i, name in enumerate(names)]
    assert related_questions(ASKED, hits, set(), None) == names[:3]


def test_a_chinese_visitor_gets_them_in_chinese(monkeypatch):
    model = Recorder(
        name="openai",
        answer=Answer(text="先写测试。", cited=[0], next_questions=["你怎么审查代码？", "发布出问题怎么办？"]),
    )
    reply, provider, _ = ask("你怎么测试代码？", [TESTS, REVIEW, RELEASE], monkeypatch, provider=model)
    assert provider.context.next_questions == [REVIEW["section"], RELEASE["section"]]
    assert reply.related == ["你怎么审查代码？", "发布出问题怎么办？"]


@pytest.mark.parametrize("returned", [[], ["你怎么审查代码？"], [REVIEW["section"], RELEASE["section"]]])
def test_untranslated_ones_are_left_out(monkeypatch, returned):
    model = Recorder(name="openai", answer=Answer(text="先写测试。", cited=[0], next_questions=returned))
    reply, _, _ = ask("你怎么测试代码？", [TESTS, REVIEW, RELEASE], monkeypatch, provider=model)
    assert reply.related == []


def test_the_model_is_asked_for_them_only_when_needed():
    assert '"next"' not in system_prompt(GenerationContext())
    context = GenerationContext(next_questions=[REVIEW["section"]])
    prompt = system_prompt(context)
    assert REVIEW["section"] in prompt and '"next": [<' in prompt  # described, and in the example
    assert '"next" too, with exactly 1' in conversation("你好吗？", [], context)[-1]["content"]
    assert "next" not in conversation("你好吗？", [], GenerationContext())[-1]["content"]
    odd = '{"answer": "ok", "cited": [], "state": "answered", "next": %s}'
    assert parse_answer(odd % '["a?", 3, "b?"]', 0).next_questions == ["a?", "b?"]
    assert parse_answer(odd % '"a?"', 0).next_questions == []


# ------------------------------------------------------------- link previews ---


@pytest.fixture
def page(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.api import routes
    from app.portfolio.models import Branding, Owner, PortfolioConfig

    urls = {"avatar": None, "share": None}

    class Image:
        def __init__(self, kind):
            self.kind = kind

        @property
        def url(self):
            if isinstance(urls[self.kind], Exception):
                raise urls[self.kind]
            return urls[self.kind]

    monkeypatch.setattr(routes, "avatar", Image("avatar"))
    monkeypatch.setattr(routes, "share_image", Image("share"))
    monkeypatch.setattr(main.settings, "render_external_url", "https://ada.example")

    def get(name="Ada", headline='Engineer <b>"x"</b> | 工程师', site="Kid", **images):
        urls.update(images)
        config = PortfolioConfig(
            branding=Branding(site_name=site), owner=Owner(name=name, headline=headline)
        )
        monkeypatch.setattr(main, "load_config", lambda: config)
        text = TestClient(main.app).get("/").text
        return re.search(r"<title>(.*)</title>", text)[1], re.search(r'og:image" content="([^"]*)', text)[1]

    return get


def test_the_title_has_the_headline_and_stays_text(page):
    assert page()[0] == "Kid — Engineer &lt;b&gt;&quot;x&quot;&lt;/b&gt;"
    assert page(headline="")[0] == "Kid"


def test_the_picture_is_the_owners_then_the_avatar_then_the_initial(page):
    base = "https://ada.example"
    assert page()[1] == f"{base}/static/img/initials/a.png"
    assert page(name="")[1].endswith("/k.png")
    assert page(name="琪")[1].endswith("/a.png")
    assert page(avatar="/api/v1/profile/avatar")[1] == f"{base}/api/v1/profile/avatar"
    assert page(share="/api/v1/profile/share")[1] == f"{base}/api/v1/profile/share"


def test_the_page_opens_when_the_file_storage_is_down(page):
    assert page(share=RuntimeError("bucket down"))[1].endswith("/a.png")


def test_every_initial_has_a_picture():
    folder = Path(__file__).resolve().parents[2] / "frontend/img/initials"
    assert sorted(file.stem for file in folder.glob("*.png")) == list("abcdefghijklmnopqrstuvwxyz")
