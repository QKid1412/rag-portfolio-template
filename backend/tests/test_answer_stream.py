"""`/query/stream`: the same answer as `/query`, shown while it is written."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.api import routes  # noqa: E402
from app.llm.base import GenerationContext, Passage  # noqa: E402
from app.llm.drafts import DraftReader  # noqa: E402
from app.llm.openai_provider import OpenAIProvider  # noqa: E402
from app.models.schemas import QueryResponse  # noqa: E402
from test_sources_and_skins import as_owner, client  # noqa: E402, F401

URL = "/api/v1/query/stream"


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def answers(client, monkeypatch):  # noqa: F811
    """The site, with an answer that arrives in two parts."""
    routes.limiter.reset()

    def query(question, *, on_text=None, **_):
        for text in ("I built", "I built payments. 好。") if on_text else ():
            on_text(text)
        return QueryResponse(answer="I built payments. 好。", sources=[], latency_ms=1, evidence="strong")

    monkeypatch.setattr(routes.rag_service, "query", query)
    yield client
    routes.limiter.reset()


def test_the_last_event_is_what_query_returns(answers):
    response = answers.post(URL, json={"question": "What did you build?"})
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in response.headers["cache-control"]
    *texts, done = events(response)
    assert [e["text"] for e in texts] == ["I built", "I built payments. 好。"]
    assert done["type"] == "done"
    assert done["response"] == answers.post("/api/v1/query", json={"question": "What did you build?"}).json()
    assert "evidence" not in done["response"]


def test_the_owner_can_have_answers_appear_whole(answers):
    as_owner(answers)
    ask = {"question": "What did you build?"}
    for on in (False, True):
        saved = answers.put("/api/v1/settings", json={"live_answers": on})
        assert saved.status_code == 200 and saved.json()["settings"]["live_answers"] is on
        *texts, done = events(answers.post(URL, json=ask))
        assert bool(texts) is on
        assert done["response"]["answer"] == "I built payments. 好。"


def test_only_the_owner_can_switch_it(answers):
    assert answers.put("/api/v1/settings", json={"live_answers": False}).status_code == 401


def test_a_failure_says_nothing_about_the_cause(answers, monkeypatch):
    def broken(*_, **__):
        raise RuntimeError("secret path C:/keys")

    monkeypatch.setattr(routes.rag_service, "query", broken)
    (error,) = events(answers.post(URL, json={"question": "Hi there, what is this?"}))
    assert error["type"] == "error" and "secret" not in error["detail"]


def test_both_ways_of_asking_share_one_limit(answers):
    ask = {"question": "What did you build?"}
    codes = [answers.post(url, json=ask).status_code for _ in range(10) for url in (URL, "/api/v1/query")]
    assert set(codes) == {200}
    assert answers.post(URL, json=ask).status_code == 429
    assert answers.post("/api/v1/query", json=ask).status_code == 429


def test_openai_replies_are_read_as_they_come():
    raw = '{"state": "answered", "cited": [1], "answer": "Hi \\"there\\" \\ud83d\\ude00 \\n好", "next": ["More?"]}'
    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        pieces = [raw[i : i + 2] for i in range(0, len(raw), 2)]
        yield SimpleNamespace(choices=[])
        for piece in [*pieces, None]:
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=piece))])

    drafts = []
    provider = OpenAIProvider("k", "m", client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))))
    answer = provider.generate_answer("Q?", [Passage(text="Hi", document_id="d", filename="a.md")], GenerationContext(on_draft=drafts.append))
    assert sent["stream"] is True
    assert answer.text == drafts[-1].text == 'Hi "there" 😀 \n好'
    assert answer.next_questions == ["More?"]
    assert [d.finished for d in drafts].count(True) == 1 and drafts[-1].finished
    # Each draft continues the one before, with no half characters.
    assert all(b.text.startswith(a.text) for a, b in zip(drafts, drafts[1:]))


def test_a_backslash_before_the_closing_quote_is_not_an_escape():
    drafts = []
    DraftReader(drafts.append).feed('{"state": "answered", "answer": "C:\\\\", "cited": []}')
    assert drafts[-1].text == "C:\\" and drafts[-1].finished
