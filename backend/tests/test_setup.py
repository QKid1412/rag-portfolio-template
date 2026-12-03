"""Tests for one-click portfolio setup.

The safety property under test throughout: importing produces a draft and
writes nothing. Only `apply_draft` mutates state.
"""

from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.setup import extract  # noqa: E402
from app.setup.generate import build_draft, guess_display_name  # noqa: E402
from app.setup.models import DraftQuestion, PortfolioDraft  # noqa: E402

RESUME = """Jordan Avery
jordan@example.com · Berlin

SUMMARY
Backend engineer with six years building payment systems. I care about
boring, observable software and about making on-call survivable.

EXPERIENCE

Senior Engineer, Northwind Pay
2021 - present
Rebuilt the settlement pipeline to process 4x volume with fewer incidents.
Owned the ledger service and its migration from Postgres to CockroachDB.

Engineer, Tidewater
2019 - 2021
Built internal tooling for reconciliation and dispute handling.

PROJECTS
Ledger Replay - a deterministic replay harness for financial events.
Written in Go, used to reproduce production incidents locally.

SKILLS
Go, Python, Postgres, Kafka, Terraform

INTERESTS
Long-distance cycling and repairing mechanical keyboards.
"""


# ------------------------------------------------------------ sectioning ---


def test_resume_splits_into_classified_sections():
    sections = extract.split_sections(RESUME, source="resume")
    by_title = {s.title.lower(): s for s in sections}

    assert by_title["summary"].bucket == "intro"
    assert by_title["experience"].bucket == "work"
    assert by_title["projects"].bucket == "craft"
    assert by_title["interests"].bucket == "backstage"


def test_thin_sections_merge_into_their_neighbour_without_losing_content():
    """A five-word SKILLS list is a bad retrieval unit on its own.

    It gets folded into the preceding section in the same bucket, so the
    content survives but the index isn't polluted with fragments.
    """
    sections = extract.split_sections(RESUME, source="resume")
    titles = [s.title.lower() for s in sections]

    assert "skills" not in titles
    projects = next(s for s in sections if s.title.lower() == "projects")
    assert "Terraform" in projects.content   # the skills list is still there
    assert "## SKILLS" in projects.content   # and still labelled


def test_section_content_survives_the_split():
    sections = extract.split_sections(RESUME, source="resume")
    experience = next(s for s in sections if s.title.lower() == "experience")
    assert "Northwind Pay" in experience.content
    assert "CockroachDB" in experience.content
    # The heading itself is not duplicated into the body.
    assert not experience.content.strip().startswith("EXPERIENCE")


def test_prose_without_headings_stays_one_section():
    """Shredding heading-less prose into fragments would ruin retrieval."""
    sections = extract.split_sections(
        "I build things. I have done so for a while now, mostly backend "
        "systems for companies that move money around carefully."
    )
    assert len(sections) == 1


def test_classification_falls_back_rather_than_dropping_content():
    sections = extract.split_sections("MYSTERY SECTION\nSome words that go on a while here.")
    assert len(sections) == 1
    assert sections[0].bucket in extract.BUCKETS


def test_display_name_is_read_off_the_top():
    sections = extract.split_sections(RESUME, source="resume")
    assert guess_display_name(sections) == "Jordan Avery"


def test_display_name_ignores_emails_and_numbers():
    sections = extract.split_sections("contact@example.com\n2019 - 2021\nreal words here")
    assert guess_display_name(sections) == ""


# --------------------------------------------------------------- LinkedIn ---


def _linkedin_zip(files: dict[str, list[dict]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for name, rows in files.items():
            out = io.StringIO()
            writer = csv.DictWriter(out, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
            zf.writestr(name, out.getvalue())
    return buffer.getvalue()


def test_linkedin_export_becomes_readable_prose():
    archive = _linkedin_zip(
        {
            "Positions.csv": [
                {
                    "Company Name": "Northwind Pay",
                    "Title": "Senior Engineer",
                    "Description": "Owned the ledger service.",
                    "Started On": "Jan 2021",
                    "Finished On": "",
                },
                {
                    "Company Name": "Tidewater",
                    "Title": "Engineer",
                    "Description": "Reconciliation tooling.",
                    "Started On": "Jun 2019",
                    "Finished On": "Dec 2020",
                },
            ]
        }
    )
    sections = extract.extract_linkedin(archive)
    assert len(sections) == 1
    assert sections[0].bucket == "work"
    assert "Senior Engineer at Northwind Pay" in sections[0].content
    assert "Owned the ledger service." in sections[0].content
    assert sections[0].facts["position_count"] == 2


def test_a_non_zip_gets_a_useful_message():
    with pytest.raises(ValueError, match="LinkedIn export"):
        extract.extract_linkedin(b"this is not a zip file")


def test_an_empty_zip_says_what_was_expected():
    with pytest.raises(ValueError, match="Positions.csv"):
        extract.extract_linkedin(_linkedin_zip({"Unrelated.csv": [{"a": "1"}]}))


# ----------------------------------------------------------------- GitHub ---


def test_github_rejects_a_malformed_username_without_calling_out():
    with pytest.raises(extract.GitHubError, match="not a valid"):
        extract.fetch_github("not a username!")


def test_github_repos_become_a_section_with_language_facts(monkeypatch):
    payload = json.dumps(
        [
            {"name": "ledger-replay", "description": "Replay harness.", "language": "Go",
             "stargazers_count": 12, "fork": False, "topics": ["finance"]},
            {"name": "dotfiles", "description": "My setup.", "language": "Shell",
             "stargazers_count": 0, "fork": False, "topics": []},
            {"name": "kafka-tools", "description": "Helpers.", "language": "Go",
             "stargazers_count": 3, "fork": False, "topics": []},
            {"name": "someone-elses", "description": "Forked.", "language": "Rust",
             "stargazers_count": 0, "fork": True, "topics": []},
        ]
    ).encode()

    class FakeResponse:
        def read(self):
            return payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(extract.urllib.request, "urlopen", lambda *a, **k: FakeResponse())

    sections = extract.fetch_github("jordan")
    assert len(sections) == 1
    section = sections[0]
    assert section.bucket == "craft"
    assert section.facts["top_language"] == "Go"
    assert section.facts["repo_count"] == 3   # the fork is excluded
    assert "Forked." not in section.content


# ------------------------------------------------------------------ draft ---


def test_draft_builds_levels_only_for_buckets_that_got_content():
    sections = extract.split_sections(RESUME, source="resume")
    draft = build_draft(sections, use_llm=False)

    keys = [level.key for level in draft.levels]
    assert keys == ["intro", "work", "craft", "backstage"]
    # The professional material is public; only the personal side is optional.
    assert [level.access for level in draft.levels] == ["public", "public", "public", "challenge"]


def test_draft_skips_levels_with_no_material():
    sections = extract.split_sections("SUMMARY\nI am a person who does things well.")
    draft = build_draft(sections, use_llm=False)
    assert [level.key for level in draft.levels] == ["intro"]


def test_draft_questions_belong_to_the_optional_tier_only():
    sections = extract.split_sections(RESUME, source="resume")
    draft = build_draft(sections, use_llm=False)
    assert draft.questions
    assert {q.level_key for q in draft.questions} == {"backstage"}


def test_a_draft_without_personal_material_asks_no_questions():
    sections = [s for s in extract.split_sections(RESUME, source="resume") if s.bucket != "backstage"]
    draft = build_draft(sections, use_llm=False)
    assert all(level.access == "public" for level in draft.levels)
    assert draft.questions == []


def test_heuristic_questions_only_come_from_observed_facts(monkeypatch):
    """Never invent an expected answer from prose."""
    section = extract.Section(
        title="Public projects",
        content="## a\nsomething",
        bucket="craft",
        source="github",
        facts={"repo_count": 7, "top_language": "Go", "languages": ["Go", "Shell"]},
    )
    personal = extract.Section(title="Interests", content="Climbing.", bucket="backstage")
    draft = build_draft([section, personal], use_llm=False)
    real = [q for q in draft.questions if q.include and q.prompt]

    number = next(q for q in real if q.type == "number")
    assert number.expected == "7"

    choice = next(q for q in real if q.type == "multiple_choice")
    correct = next(o for o in choice.options if o.id == choice.expected)
    assert correct.text == "Go"


def test_placeholder_questions_are_excluded_by_default():
    """Half-written prompts must not reach a live portfolio."""
    sections = extract.split_sections(RESUME, source="resume")
    draft = build_draft(sections, use_llm=False)
    for question in draft.questions:
        if not question.prompt.strip():
            assert question.include is False


def test_draft_warns_when_it_could_not_find_a_name():
    draft = build_draft(
        extract.split_sections("SUMMARY\nSome text with no name at the top at all."),
        use_llm=False,
    )
    assert any("name" in w.lower() for w in draft.warnings)


def test_empty_sources_produce_a_warning_not_a_crash():
    draft = build_draft([], use_llm=False)
    assert draft.warnings
    assert draft.levels == []


def test_draft_reports_how_it_was_generated():
    draft = build_draft(extract.split_sections(RESUME), use_llm=False)
    assert draft.generated_by == "heuristic"


# ------------------------------------------------------------------ apply ---


class FakeRegistry:
    def __init__(self):
        self.documents = []

    def list_documents(self):
        return list(self.documents)


class FakeIngestion:
    """Records what would have been indexed, without touching a vector store."""

    def __init__(self):
        self.registry = FakeRegistry()
        self.ingested = []
        self.deleted = []

    def ingest_upload(self, upload, level_id=None):
        content = upload.file.read().decode("utf-8")
        record = {"id": f"doc{len(self.ingested)}", "filename": upload.filename,
                  "level_id": level_id, "content": content}
        self.ingested.append(record)
        self.registry.documents.append(record)
        return record

    def delete_document(self, document_id):
        self.deleted.append(document_id)
        self.registry.documents = [
            d for d in self.registry.documents if d["id"] != document_id
        ]


@pytest.fixture
def store(tmp_path):
    from app.portfolio.store import PortfolioStore

    return PortfolioStore(directory=tmp_path)


def _draft() -> PortfolioDraft:
    return build_draft(extract.split_sections(RESUME, source="resume"), use_llm=False)


def test_apply_creates_levels_documents_and_questions(store):
    from app.setup.apply import apply_draft

    draft = _draft()
    draft.questions.append(
        DraftQuestion(key="q-extra", level_key="backstage", type="yes_no",
                      prompt="Do they work on backend systems?", expected="yes")
    )
    ingestion = FakeIngestion()

    result = apply_draft(draft, store, ingestion, mode="replace")

    assert result.levels_created == 4
    assert result.documents_created == len([d for d in draft.documents if d.include])
    assert result.questions_created >= 1

    config = store.load()
    assert [level.name for level in config.ordered_levels()][0] == "The Surface"
    assert config.owner.name == "Jordan Avery"
    assert config.branding.site_name == "Jordan Avery"


def test_apply_assigns_every_document_to_a_real_level(store):
    from app.setup.apply import apply_draft

    ingestion = FakeIngestion()
    apply_draft(_draft(), store, ingestion, mode="replace")

    level_ids = {level.id for level in store.load().levels}
    assert ingestion.ingested
    for record in ingestion.ingested:
        assert record["level_id"] in level_ids


def test_an_optional_tier_without_questions_stays_closed_and_says_so(store):
    """Failing closed: an optional tier is never opened just because it has
    no questions yet, and the owner is told why nobody can open it."""
    from app.setup.apply import apply_draft

    draft = _draft()
    for question in draft.questions:
        question.include = False

    result = apply_draft(draft, store, ingestion := FakeIngestion(), mode="replace")

    optional = [level for level in store.load().levels if level.access == "challenge"]
    assert optional and not optional[0].challenges
    assert any("stays closed" in w for w in result.warnings)
    assert ingestion.ingested


def test_apply_skips_invalid_questions_and_says_which(store):
    from app.setup.apply import apply_draft

    draft = _draft()
    draft.questions.append(
        DraftQuestion(key="bad", level_key="intro", type="number",
                      prompt="How many?", expected="not a number")
    )
    result = apply_draft(draft, store, FakeIngestion(), mode="replace")

    assert any("Skipped a question" in w for w in result.warnings)
    # The rest of the import still went through.
    assert result.levels_created == 4


def test_merge_mode_keeps_existing_levels(store):
    from app.setup.apply import apply_draft

    apply_draft(_draft(), store, FakeIngestion(), mode="replace")
    before = len(store.load().levels)

    apply_draft(_draft(), store, FakeIngestion(), mode="merge")
    assert len(store.load().levels) == before * 2

    # Ids stay unique so retrieval can still resolve them.
    ids = [level.id for level in store.load().levels]
    assert len(ids) == len(set(ids))


def test_replace_mode_removes_existing_documents(store):
    from app.setup.apply import apply_draft

    ingestion = FakeIngestion()
    apply_draft(_draft(), store, ingestion, mode="replace")
    first_batch = [record["id"] for record in ingestion.ingested]

    apply_draft(_draft(), store, ingestion, mode="replace")
    assert set(first_batch).issubset(set(ingestion.deleted))


def test_apply_with_nothing_selected_changes_nothing(store):
    from app.setup.apply import apply_draft

    draft = _draft()
    for level in draft.levels:
        level.include = False

    ingestion = FakeIngestion()
    result = apply_draft(draft, store, ingestion, mode="replace")

    assert result.levels_created == 0
    assert result.documents_created == 0
    assert ingestion.ingested == []
    assert result.warnings


def test_building_a_draft_writes_nothing(store, monkeypatch):
    """The safety property: import is read-only."""
    from app.setup.apply import apply_draft  # noqa: F401  (import only)

    before = store.load().model_dump_json()
    build_draft(extract.split_sections(RESUME), use_llm=False)
    assert store.load().model_dump_json() == before
