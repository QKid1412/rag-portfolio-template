"""End-to-end smoke test: the real server, real embeddings, throwaway data.

Starts Uvicorn in a subprocess with every data directory pointed at a temp
dir, then walks the journey a visitor and the owner actually take over HTTP:
health, a question, a locked document staying out of reach, a challenge
unlocking the next level, knowledge mode opening everything, and the admin
surface refusing anonymous requests.

The other suites test these rules in-process; this one proves the assembled
application boots and enforces them end to end. Skipped when local embeddings
aren't installed, because a no-key install cannot index anything.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytest.importorskip("sentence_transformers", reason="local embeddings not installed")
httpx = pytest.importorskip("httpx")

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "sample-data" / "levels"
ADMIN_KEY = "smoke-admin-key-0123456789abcdef"


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    data = tmp_path_factory.mktemp("smoke-data")
    port = _free_port()
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "backend"),
        "UPLOAD_DIR": str(data / "uploads"),
        "CHROMA_DIR": str(data / "chroma"),
        "PORTFOLIO_DIR": str(data / "portfolio"),
        "PROFILE_DIR": str(data / "profile"),
        # Empty, so documents shipped in content/ never change what this expects.
        "CONTENT_DIR": str(data / "content"),
        "ADMIN_API_KEY": ADMIN_KEY,
        "PROGRESS_SECRET": "smoke-progress-secret",
        # Set explicitly so a key in the developer's .env is never used here.
        "OPENAI_API_KEY": "",
        "USE_LOCAL_EMBEDDINGS": "true",
        "ANONYMIZED_TELEMETRY": "False",
    }
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        deadline = time.time() + 120
        while time.time() < deadline:
            if process.poll() is not None:
                pytest.fail("the server exited during startup")
            try:
                if httpx.get(f"{base}/api/v1/health", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            pytest.fail("the server did not become ready within 120 s")
        yield base, data
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()


def _cited(answer: dict) -> set[str]:
    return {source["filename"] for source in answer["sources"]}


def test_the_visitor_and_owner_journey(server):
    base, data = server
    guest = httpx.Client(base_url=base, timeout=120)
    owner = httpx.Client(base_url=base, timeout=120, headers={"X-API-Key": ADMIN_KEY})

    # 1-2. it starts, and both probes answer
    health = guest.get("/api/v1/health").json()
    assert health["status"] == "ok", health
    assert guest.head("/").status_code == 200

    # 10. the admin surface refuses anonymous requests
    for method, path in (
        ("GET", "/api/v1/documents"),
        ("GET", "/api/v1/admin/questions"),
        ("PUT", "/api/v1/settings"),
        ("POST", "/api/v1/setup/apply"),
    ):
        assert guest.request(method, path, json={}).status_code == 401, path

    # the owner indexes one document per level
    levels = {level["id"]: level for level in owner.get("/api/v1/levels").json()["levels"]}
    for sample, level_id in (
        ("01-surface-introduction.md", "surface"),
        ("02-work-experience.md", "work"),
        ("04-backstage-hidden.md", "backstage"),
    ):
        with (SAMPLES / sample).open("rb") as handle:
            response = owner.post(
                "/api/v1/documents/upload",
                files={"file": (sample, handle, "text/markdown")},
                data={"level_id": level_id},
            )
        assert response.status_code == 200, response.text
    assert "work" in levels and "backstage" in levels

    # 3-6. a new visitor asks; the answer is well-formed and locked levels stay out
    state = guest.get("/api/v1/portfolio/state").json()
    token = state["progress_token"]
    assert [level["id"] for level in state["levels"] if level["unlocked"]] == ["surface"]

    deep = guest.post(
        "/api/v1/query",
        json={"question": "Tell me about their working philosophy and side quests.", "progress_token": token},
    )
    assert deep.status_code == 200
    answer = deep.json()
    assert {"answer", "sources", "state"} <= answer.keys()
    assert answer["state"] in {"answered", "unknown", "locked"}
    assert _cited(answer) <= {"01-surface-introduction.md"}, answer["sources"]

    work_question = {
        "question": "What did they do as a software developer, and what databases and APIs did they work with?"
    }
    before = guest.post("/api/v1/query", json={**work_question, "progress_token": token}).json()
    assert "02-work-experience.md" not in _cited(before)

    # 7. answering the entry level's questions unlocks the next one
    for challenge_id, reply in (("surface-education", "business and computer science"), ("surface-open", "yes")):
        result = guest.post(
            "/api/v1/challenges/attempt",
            json={"level_id": "surface", "challenge_id": challenge_id, "answer": reply, "progress_token": token},
        ).json()
        assert result["correct"], result
        token = result["progress_token"]
    assert "work" in result["newly_unlocked"]

    # 8. the newly unlocked document is now searchable; the deepest is not
    after = guest.post("/api/v1/query", json={**work_question, "progress_token": token}).json()
    assert "02-work-experience.md" in _cited(after), after["sources"]
    assert "04-backstage-hidden.md" not in _cited(after)

    # 9. knowledge mode searches everything, for a visitor with no progress
    assert owner.put("/api/v1/settings", json={"levels_enabled": False}).status_code == 200
    try:
        open_answer = guest.post(
            "/api/v1/query", json={"question": "Tell me about their working philosophy and side quests."}
        ).json()
        assert "04-backstage-hidden.md" in _cited(open_answer), open_answer["sources"]
    finally:
        owner.put("/api/v1/settings", json={"levels_enabled": True})

    # switching back restores gating for the same visitor
    state = guest.get("/api/v1/portfolio/state", params={"progress_token": token}).json()
    assert sorted(level["id"] for level in state["levels"] if level["unlocked"]) == ["surface", "work"]

    # everything the run wrote landed in the throwaway directory
    assert any((data / "chroma").iterdir())
    assert (data / "portfolio" / "portfolio.json").exists()
