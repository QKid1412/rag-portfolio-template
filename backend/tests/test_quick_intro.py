"""The owner's 30-second introduction: saved in the console, public only when on."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_sources_and_skins import as_owner, client  # noqa: E402, F401

INTRO = {
    "show": True,
    "title": "In short | 简单说",
    "items": [{"label": "Now | 现在", "text": "Backend work. | 做后端。"}, {"label": "", "text": "Open to new roles."}],
}


def shown(client):  # noqa: F811
    return client.get("/api/v1/portfolio/state").json()["quick_intro"]


def save(client, **changes):  # noqa: F811
    return client.put("/api/v1/settings", json={"quick_intro": {**INTRO, **changes}})


def test_it_is_off_until_the_owner_turns_it_on(client):  # noqa: F811
    assert shown(client) is None
    assert save(client).status_code == 401
    as_owner(client)
    assert save(client).status_code == 200
    assert shown(client) == INTRO


def test_switched_off_not_even_its_text_is_sent_but_it_is_kept(client):  # noqa: F811
    as_owner(client)
    save(client, show=False)
    state = client.get("/api/v1/portfolio/state")
    assert shown(client) is None and "Backend work" not in state.text
    kept = client.get("/api/v1/settings").json()["settings"]["quick_intro"]
    assert kept["items"] == INTRO["items"] and kept["show"] is False


def test_without_any_text_there_is_nothing_to_show(client):  # noqa: F811
    as_owner(client)
    assert save(client, items=[]).status_code == 200
    assert shown(client) is None


def test_other_settings_leave_it_alone(client):  # noqa: F811
    as_owner(client)
    save(client)
    client.put("/api/v1/settings", json={"jokes_enabled": False})
    assert shown(client) == INTRO


@pytest.mark.parametrize(
    "items", [[{"text": "x"}] * 7, [{"text": ""}], [{"text": "x" * 501}], [{"text": "x", "label": "y" * 101}]]
)
def test_its_size_has_limits(client, items):  # noqa: F811
    as_owner(client)
    assert save(client, items=items).status_code == 422
