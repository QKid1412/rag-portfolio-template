"""The question templates in content-templates/ are meant to be filled in and
uploaded as they are, so they have to parse into clean question sections:
hints in comments never reach the index, and an unanswered question adds
nothing to it.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from app.services.document_parser import chunk_sections, extract_text, normalize_text  # noqa: E402

TEMPLATES = sorted((ROOT / "content-templates").glob("*/*.md"))


def _chunks(path: Path):
    return chunk_sections(normalize_text(extract_text(path)), chunk_size=1200, overlap=0)


def test_there_are_english_and_chinese_templates():
    languages = {path.parent.name for path in TEMPLATES}
    assert {"en", "zh"} <= languages
    assert len([p for p in TEMPLATES if p.parent.name == "en"]) >= 15
    assert len([p for p in TEMPLATES if p.parent.name == "zh"]) >= 15


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_an_empty_template_indexes_nothing(path):
    # Every question unanswered: nothing to quote, hints included.
    assert _chunks(path) == []


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_a_template_is_a_title_and_questions(path):
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines[0].startswith("# ")
    questions = [line for line in lines if line.startswith("## ")]
    assert len(questions) >= 10
    assert len(set(questions)) == len(questions), "a question appears twice"


def test_answers_are_indexed_under_their_question_and_hints_are_not(tmp_path):
    filled = tmp_path / "food.md"
    filled.write_text(
        "# Food\n\n<!-- a hint\nover two lines -->\n\n"
        "## What's your favourite food?\n<!-- e.g. a dish -->\nDumplings, every time.\n\n"
        "## What food do you hate?\n",
        encoding="utf-8",
    )
    chunks = _chunks(filled)
    assert [(c.section, c.text) for c in chunks] == [("What's your favourite food?", "Dumplings, every time.")]
    assert "hint" not in extract_text(filled)


def test_comments_are_only_stripped_from_markdown(tmp_path):
    note = tmp_path / "note.txt"
    note.write_text("Keep <!-- this --> as written.", encoding="utf-8")
    assert extract_text(note) == "Keep <!-- this --> as written."
