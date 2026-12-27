"""scripts/check_answers.py: how answers are judged and compared."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from check_answers import compare, problems  # noqa: E402

CASE = {"id": "a", "question": "?", "must": [["C#", ".NET"], ["port"]], "must_not": ["React"], "serious": True}


def reply(answer, state="answered"):
    return {"state": state, "answer": answer}


def test_each_group_needs_one_of_its_words():
    assert problems(CASE, reply("Port software in c#.")) == []
    assert problems(CASE, reply("Software in C#.")) == ["doesn't say port"]
    assert problems(CASE, reply("Port software in .NET and React!")) == ["says React", "not serious (!)"]
    assert problems(CASE, reply("", "locked")) == ["locked instead of answered"]


def test_better_and_worse_are_told_apart():
    good, bad = reply("C# at a port."), reply("No idea.")
    cases = [{**CASE, "id": key} for key in "abcd"]
    now = {"a": good, "b": bad, "c": bad}
    assert compare(cases, {"a": bad, "b": good, "c": bad}, now) == {"better": ["a"], "worse": ["b"], "failing": ["c"]}
