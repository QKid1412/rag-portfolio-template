"""Business-rule tests for access tiers, invitations, and answer validation.

Run with:  python -m pytest backend/tests -q      (from the repository root)

These cover the rules that must not regress. Retrieval and generation are
stubbed, so the suite needs no API key, no model download, and no network.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm.base import Answer, Verdict  # noqa: E402
from app.llm.local_provider import LocalProvider  # noqa: E402
from app.portfolio.challenges import ChallengeError, get_hint, grade, public_challenges  # noqa: E402
from app.portfolio.grading import grade_answer  # noqa: E402
from app.portfolio.invitations import Invitation  # noqa: E402
from app.portfolio.models import (  # noqa: E402
    Branding,
    Challenge,
    ContactLink,
    Footer,
    Level,
    PortfolioConfig,
    PortfolioSettings,
    QuestionOption,
)
from app.portfolio.progress import Progress, decode, encode  # noqa: E402
from app.portfolio.unlocking import (  # noqa: E402
    requirement_text,
    resolve_access,
    visible_levels,
)
from app.rag.access import build_policy  # noqa: E402


# ------------------------------------------------------------- fixtures ---


def resolve_unlocked(config, progress, invitations=None) -> set[str]:
    return set(resolve_access(config, progress, invitations).open_tiers)


class FakeProvider:
    """Stands in for a language model. Records whether it was consulted."""

    name = "fake"
    available = True

    def __init__(self, verdict: bool = True) -> None:
        self.verdict = verdict
        self.calls = 0

    def generate_answer(self, question, passages):
        return Answer(text="stub", cited=[])

    def summarize(self, text):
        return None

    def evaluate_answer(self, question, expected, given):
        self.calls += 1
        return Verdict(correct=self.verdict, feedback="stub")


class FakeRegistry:
    """Minimal registry double: what access control reads."""

    def __init__(self, documents: dict[str, str | None], reserved: dict[str, str] | None = None):
        # document_id -> tier id; document_id -> invitation id
        self.documents = documents
        self.reserved = reserved or {}

    def list_documents(self):
        return [
            {"id": d, "level_id": lv, "invitation_id": self.reserved.get(d)}
            for d, lv in self.documents.items()
        ]


def build_config(levels_enabled: bool = True) -> PortfolioConfig:
    return PortfolioConfig(
        settings=PortfolioSettings(levels_enabled=levels_enabled),
        branding=Branding(site_name="Test"),
        levels=[
            Level(id="one", name="One", order=1, access="public"),
            Level(
                id="two",
                name="Two",
                order=2,
                access="challenge",
                required_correct=2,
                challenges=[
                    Challenge(id="q1", type="yes_no", prompt="Yes?", expected="yes"),
                    Challenge(id="q2", type="number", prompt="How many?", expected="7"),
                ],
            ),
            Level(
                id="three",
                name="Three",
                order=3,
                access="challenge",
                require_all=True,
                challenges=[
                    Challenge(
                        id="q3",
                        type="multiple_choice",
                        prompt="Which?",
                        expected="b",
                        options=[
                            QuestionOption(id="a", text="Redis"),
                            QuestionOption(id="b", text="Kafka"),
                        ],
                    )
                ],
            ),
            Level(
                id="secret",
                name="Secret",
                order=4,
                access="challenge",
                listed=False,
                challenges=[Challenge(id="q4", type="yes_no", prompt="Sure?", expected="yes")],
            ),
            Level(id="inner", name="Inner", order=5, access="invitation"),
        ],
    )


DOCS = {
    "doc1": "one", "doc2": "two", "doc3": "three", "doc4": "secret",
    "doc5": None, "doc6": "inner", "doc7": "inner",
}


def registry() -> FakeRegistry:
    # doc7 is in the inner tier but meant only for invitation "inv_a".
    return FakeRegistry(dict(DOCS), reserved={"doc7": "inv_a"})


def solved(**levels) -> Progress:
    progress = Progress()
    for level_id, ids in levels.items():
        for challenge_id in ids:
            progress.mark_solved(level_id, challenge_id)
    return progress


def invitation(id_: str, tiers: list[str], **fields) -> Invitation:
    return Invitation(
        id=id_, label=id_, tier_ids=tiers, code_hash="x", created_at=int(time.time()), **fields
    )


INVITATIONS = [
    invitation("inv_a", ["inner"]),
    invitation("inv_b", ["inner"]),
    invitation("inv_old", ["inner"], revoked_at=1),
    invitation("inv_late", ["inner"], expires_at=1),
    invitation("inv_two", ["two"]),
]


def holding(*ids: str, progress: Progress | None = None) -> Progress:
    progress = progress or Progress()
    for i in ids:
        progress.add_invitation(i)
    return progress


def allowed(config, progress, invitations=INVITATIONS) -> set[str]:
    return set(build_policy(config, registry(), progress, invitations).allowed_document_ids)


# ------------------------------------------------------- access control ---


def test_a_new_visitor_reads_only_public_documents():
    policy = build_policy(build_config(), registry(), Progress(), INVITATIONS)
    assert policy.unrestricted is False
    # doc5 has no tier, so it belongs to the first public tier.
    assert set(policy.allowed_document_ids) == {"doc1", "doc5"}


def test_a_portfolio_without_tiers_is_unrestricted():
    policy = build_policy(PortfolioConfig(), FakeRegistry(dict(DOCS)), Progress())
    assert policy.unrestricted is True
    assert policy.filter_for_store() is None


def test_without_tiers_a_reserved_document_stays_reserved():
    policy = build_policy(PortfolioConfig(), registry(), Progress())
    assert policy.unrestricted is False
    assert set(policy.filter_for_store()) == set(DOCS) - {"doc7"}


def test_locked_documents_cannot_be_reached_by_forging_progress():
    """A tampered token must not widen the retrieval scope."""
    forged = decode("eyJzIjp7InR3byI6WyJxMSIsInEyIl19LCJpYXQiOjF9.notasignature")
    assert allowed(build_config(), forged) == {"doc1", "doc5"}


def test_a_forged_invitation_id_opens_nothing():
    """Invitation ids live in the signed token; one the store doesn't know,
    or one typed into a request, grants nothing."""
    progress = holding("inv_made_up")
    assert allowed(build_config(), progress) == {"doc1", "doc5"}


def test_answering_a_tiers_questions_opens_that_tier_only():
    progress = solved(two=["q1", "q2"])
    assert allowed(build_config(), progress) == {"doc1", "doc2", "doc5"}


def test_a_tier_needs_its_required_number_of_answers():
    assert "two" not in resolve_unlocked(build_config(), solved(two=["q1"]))
    assert "two" in resolve_unlocked(build_config(), solved(two=["q1", "q2"]))


def test_tiers_are_independent():
    """Opening one challenge tier never requires another."""
    unlocked = resolve_unlocked(build_config(), solved(three=["q3"]))
    assert "three" in unlocked and "two" not in unlocked


def test_answers_on_one_tier_do_not_count_for_another():
    # q1 and q2 answered under the wrong tier id: no credit for "two".
    assert "two" not in resolve_unlocked(build_config(), solved(three=["q1", "q2"]))


def test_a_challenge_tier_without_questions_stays_closed():
    config = build_config()
    config.levels[1].challenges = []
    assert "two" not in resolve_unlocked(config, solved(two=["q1", "q2"]))
    assert allowed(config, Progress()) == {"doc1", "doc5"}


def test_an_invitation_opens_its_tier_and_not_others():
    progress = holding("inv_b")
    docs = allowed(build_config(), progress)
    assert "doc6" in docs
    assert "doc2" not in docs and "doc4" not in docs


def test_invitation_specific_documents_reach_only_that_invitation():
    """Two people invited to the same tier don't see each other's documents."""
    assert "doc7" in allowed(build_config(), holding("inv_a"))
    assert "doc7" not in allowed(build_config(), holding("inv_b"))


def test_revoked_and_expired_invitations_open_nothing():
    for dead in ("inv_old", "inv_late"):
        assert allowed(build_config(), holding(dead)) == {"doc1", "doc5"}, dead


def test_revoking_an_invitation_closes_it_for_people_who_already_used_it():
    progress = holding("inv_a")
    live = [invitation("inv_a", ["inner"])]
    assert "doc6" in allowed(build_config(), progress, live)
    live[0].revoked_at = int(time.time())
    assert "doc6" not in allowed(build_config(), progress, live)


def test_an_invitation_can_open_a_challenge_tier_without_questions():
    assert "doc2" in allowed(build_config(), holding("inv_two"))


def test_invitation_tiers_stay_closed_in_knowledge_mode():
    """Switching the questions off must never publish what was shared privately."""
    config = build_config(levels_enabled=False)
    policy = build_policy(config, registry(), Progress(), INVITATIONS)
    assert policy.unrestricted is False
    assert set(policy.allowed_document_ids) == {"doc1", "doc2", "doc3", "doc4", "doc5"}


def test_knowledge_mode_without_private_content_searches_everything():
    config = build_config(levels_enabled=False)
    config.levels = [lv for lv in config.levels if lv.access != "invitation"]
    policy = build_policy(config, FakeRegistry({"doc1": "one", "doc2": "two"}), Progress())
    assert policy.unrestricted is True


def test_a_document_whose_tier_was_deleted_stays_closed():
    """A private document must never become public because its tier went away."""
    config = build_config()
    config.levels = [lv for lv in config.levels if lv.id != "inner"]
    assert "doc6" not in allowed(config, holding("inv_a"))


def test_unassigned_documents_stay_closed_without_a_public_tier():
    config = build_config()
    config.levels[0].access = "challenge"
    assert config.entry_level_id() is None
    assert "doc5" not in allowed(config, Progress())


def test_empty_scope_never_falls_through_to_an_unfiltered_search():
    policy = build_policy(build_config(), FakeRegistry({}), Progress())
    assert policy.is_empty is True
    assert policy.filter_for_store() == []  # an empty allow-list, not None


def test_the_client_cannot_choose_its_scope():
    """Only the signed token and the server's stores decide access."""
    import inspect

    from app.models.schemas import QueryRequest

    fields = set(QueryRequest.model_fields)
    assert not fields & {"allowed_document_ids", "unlocked_level_ids", "invitations", "tiers"}
    assert "progress" in inspect.signature(build_policy).parameters


# ---------------------------------------------------------- time limits ---


def test_requirement_text_reads_plainly():
    config = build_config()
    text = {level.id: requirement_text(config, level) for level in config.levels}
    assert text["one"] == "Open to everyone"
    assert text["two"] == "Answer both questions"
    assert text["three"] == "Answer the question"
    assert text["inner"] == "By invitation"

    four = Level(
        id="four",
        name="Four",
        access="challenge",
        required_correct=1,
        access_days=1,
        challenges=[
            Challenge(id=f"x{i}", type="yes_no", prompt="?", expected="yes") for i in range(3)
        ],
    )
    assert requirement_text(config, four) == "Answer 1 of 3 questions · open for 1 day"
    four.require_all = True
    assert requirement_text(config, four).startswith("Answer all 3 questions")
    assert requirement_text(build_config(levels_enabled=False), four) == "Open"


def test_time_limited_access_lapses():
    config = build_config()
    config.levels[1].access_days = 7
    progress = solved(two=["q1", "q2"])
    now = time.time()
    progress.granted["two"] = int(now - 3 * 86400)
    assert "two" in resolve_access(config, progress, now=now).open_tiers

    progress.granted["two"] = int(now - 8 * 86400)
    access = resolve_access(config, progress, now=now)
    assert "two" not in access.open_tiers
    assert "two" in access.expired_tiers


def test_a_lapsed_tier_can_be_answered_again():
    config = build_config()
    config.levels[1].access_days = 1
    progress = solved(two=["q1", "q2"])
    progress.granted["two"] = int(time.time() - 3 * 86400)

    grade(config, progress, "two", "q1", "yes")
    result = grade(config, progress, "two", "q2", "7")
    assert [lv.id for lv in result.newly_unlocked] == ["two"]
    assert time.time() - progress.granted["two"] < 60


# ---------------------------------------------------------------- answers ---


def test_correct_answers_open_the_tier():
    config, progress = build_config(), Progress()

    grade(config, progress, "two", "q1", "yes")
    result = grade(config, progress, "two", "q2", "7")

    assert result.verdict.correct is True
    assert [level.id for level in result.newly_unlocked] == ["two"]
    assert result.required_in_level == 2
    assert "two" in progress.granted


def test_incorrect_answers_do_not_open():
    config, progress = build_config(), Progress()
    result = grade(config, progress, "two", "q1", "no")
    assert result.verdict.correct is False
    assert result.newly_unlocked == []
    assert "two" not in resolve_unlocked(config, progress)


def test_a_closed_tiers_questions_can_be_answered():
    """They are the way in."""
    result = grade(build_config(), Progress(), "three", "q3", "b")
    assert [lv.id for lv in result.newly_unlocked] == ["three"]


def test_only_challenge_tiers_have_answerable_questions():
    config = build_config()
    config.levels[0].challenges = [Challenge(id="p", type="yes_no", prompt="?", expected="yes")]
    with pytest.raises(ChallengeError):
        grade(config, Progress(), "one", "p", "yes")
    with pytest.raises(ChallengeError):
        grade(config, Progress(), "inner", "anything", "yes")
    with pytest.raises(ChallengeError):
        get_hint(config, Progress(), "inner", "anything")


def test_deleting_a_question_revokes_credit_for_it():
    """Progress is intersected with the live question list."""
    config = build_config()
    progress = solved(two=["q1", "q2"])
    assert "two" in resolve_unlocked(config, progress)

    config.levels[1].challenges = [config.levels[1].challenges[0]]
    config.levels[1].required_correct = 2
    # Only one question is left, so "2 of them" now means all of them: q1.
    assert "two" in resolve_unlocked(config, progress)
    config.levels[1].challenges[0].id = "q9"
    assert "two" not in resolve_unlocked(config, progress)


def test_unlisted_tiers_stay_off_the_map_until_open():
    config = build_config()
    listed = [lv.id for lv in visible_levels(config, resolve_access(config, Progress()))]
    assert listed == ["one", "two", "three"]

    progress = solved(secret=["q4"])
    assert "secret" in [lv.id for lv in visible_levels(config, resolve_access(config, progress))]


def test_invitation_tiers_are_listed_only_for_their_holders():
    config = build_config()
    access = resolve_access(config, holding("inv_a"), INVITATIONS)
    assert "inner" in [lv.id for lv in visible_levels(config, access)]


# -------------------------------------------------------------- hints ---


def test_public_questions_never_leak_the_answer_or_the_hint():
    config = build_config()
    config.levels[1].challenges[0].hint = "Look at the intro."

    public = public_challenges(config.levels[1], Progress())
    payload = [item.model_dump() for item in public]

    assert all("expected" not in item for item in payload)
    assert all("hint" not in item for item in payload)
    assert payload[0]["has_hint"] is True

    # Multiple choice sends options but never marks the correct one.
    mc = public_challenges(config.levels[2], Progress())[0].model_dump()
    assert {o["id"] for o in mc["options"]} == {"a", "b"}
    assert "expected" not in mc


def test_public_tiers_offer_no_questions():
    config = build_config()
    config.levels[0].challenges = [Challenge(id="p", type="yes_no", prompt="?", expected="yes")]
    assert public_challenges(config.levels[0], Progress()) == []


# ------------------------------------------------------- legacy configs ---


LEGACY = {
    "settings": {"levels_enabled": True},
    "levels": [
        {"id": "surface", "name": "Surface", "order": 1, "visibility": "public",
         "unlock": {"type": "always"},
         "challenges": [{"id": "s1", "type": "yes_no", "prompt": "?", "expected": "yes"},
                        {"id": "s2", "type": "yes_no", "prompt": "?", "expected": "no"}]},
        {"id": "work", "name": "Work", "order": 2,
         "unlock": {"type": "challenges", "level_id": "surface", "required_correct": 2},
         "challenges": [{"id": "w1", "type": "yes_no", "prompt": "?", "expected": "yes"}]},
        {"id": "deep", "name": "Deep", "order": 3, "visibility": "secret",
         "unlock": {"type": "previous_level", "level_id": "work"},
         "challenges": [{"id": "d1", "type": "yes_no", "prompt": "?", "expected": "yes"}]},
        {"id": "orphan", "name": "Orphan", "order": 4,
         "unlock": {"type": "challenges", "level_id": "gone"}},
    ],
}


def test_a_legacy_config_upgrades_to_tiers():
    config = PortfolioConfig.model_validate(LEGACY)
    tiers = {lv.id: lv for lv in config.levels}

    assert config.schema_version == 2
    assert tiers["surface"].access == "public"
    # Each gated level now carries the questions that used to open it.
    assert tiers["work"].access == "challenge"
    assert [c.id for c in tiers["work"].challenges] == ["s1", "s2"]
    assert tiers["work"].required_correct == 2
    assert tiers["deep"].access == "challenge" and tiers["deep"].require_all
    assert [c.id for c in tiers["deep"].gate_challenges()] == ["w1"]
    assert tiers["deep"].listed is False
    # A rule pointing nowhere fails closed: a tier with no way in.
    assert tiers["orphan"].access == "challenge" and tiers["orphan"].challenges == []
    assert tiers["orphan"].required_count() == 0
    # Questions nothing depended on are kept, switched off.
    assert [(c.id, c.enabled) for c in tiers["deep"].challenges if c.id == "d1"] == [
        ("d1", False)
    ]


def test_old_progress_tokens_keep_their_credit():
    config = PortfolioConfig.model_validate(LEGACY)
    # Answers recorded under the level the questions used to live on.
    old = solved(surface=["s1", "s2"])
    assert "work" in resolve_unlocked(config, old)
    assert "deep" not in resolve_unlocked(config, old)
    assert "deep" in resolve_unlocked(config, solved(surface=["s1", "s2"], work=["w1"]))


def test_a_legacy_file_is_backed_up_before_it_is_rewritten(tmp_path):
    import json

    from app.portfolio.store import PortfolioStore

    (tmp_path / "portfolio.json").write_text(json.dumps(LEGACY), encoding="utf-8")
    store = PortfolioStore(directory=tmp_path)
    config = store.load()
    store.save(config)

    backup = tmp_path / "portfolio.json.bak-v1"
    assert json.loads(backup.read_text(encoding="utf-8")) == LEGACY
    assert json.loads((tmp_path / "portfolio.json").read_text())["schema_version"] == 2

    # The backup is never overwritten by later loads.
    store.invalidate()
    store.load()
    assert json.loads(backup.read_text(encoding="utf-8")) == LEGACY


def test_an_old_level_list_sent_to_the_api_is_upgraded_as_a_whole():
    from app.models.schemas import LevelsUpdateRequest

    request = LevelsUpdateRequest.model_validate({"levels": LEGACY["levels"]})
    work = next(lv for lv in request.levels if lv.id == "work")
    assert [c.id for c in work.challenges] == ["s1", "s2"]


# ------------------------------------------------------- progress token ---


def test_progress_tokens_round_trip_and_resist_tampering():
    progress = solved(two=["q1", "q2"])
    progress.add_invitation("inv_a")
    progress.granted["two"] = 1234567890
    token = encode(progress)

    decoded = decode(token)
    assert decoded.solved == {"two": ["q1", "q2"]}
    assert decoded.invitations == ["inv_a"]
    assert decoded.granted == {"two": 1234567890}
    assert decoded.visitor_id == progress.visitor_id != ""
    assert decode(token[:-4] + "0000").solved == {}
    assert decode(token[:-4] + "0000").invitations == []
    assert decode("garbage").solved == {}
    assert decode(None).solved == {}


def test_format_1_tokens_are_still_accepted():
    import base64
    import json

    from app.portfolio.progress import _sign

    body = json.dumps({"s": {"one": ["q1"]}, "iat": int(time.time())}, separators=(",", ":"))
    payload = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    decoded = decode(f"{payload}.{_sign(payload)}")
    assert decoded.solved == {"one": ["q1"]}
    assert decoded.invitations == [] and decoded.visitor_id == ""


def test_the_visitor_id_comes_from_the_server():
    first = decode(encode(Progress()))
    assert first.visitor_id
    assert decode(encode(first)).visitor_id == first.visitor_id


# ----------------------------------------------------- 7-10: validation ---


@pytest.mark.parametrize(
    "answer,expected",
    [("yes", True), ("Yes!", True), ("y", True), ("no", False), ("nope", False)],
)
def test_yes_no_validation(answer, expected):
    challenge = Challenge(id="q", type="yes_no", prompt="?", expected="yes")
    provider = FakeProvider()
    assert grade_answer(challenge, answer, provider).correct is expected
    assert provider.calls == 0  # deterministic: never reaches a model


@pytest.mark.parametrize(
    "answer,expected", [("7", True), ("about 7 years", True), ("7 years", True), ("9", False)]
)
def test_number_validation(answer, expected):
    challenge = Challenge(id="q", type="number", prompt="?", expected="7")
    provider = FakeProvider()
    assert grade_answer(challenge, answer, provider).correct is expected
    assert provider.calls == 0


def test_number_tolerance():
    challenge = Challenge(id="q", type="number", prompt="?", expected="7", tolerance=1)
    provider = FakeProvider()
    assert grade_answer(challenge, "6", provider).correct is True
    assert grade_answer(challenge, "9", provider).correct is False


@pytest.mark.parametrize("answer,expected", [("b", True), ("Kafka", True), ("a", False)])
def test_multiple_choice_validation(answer, expected):
    challenge = Challenge(
        id="q",
        type="multiple_choice",
        prompt="?",
        expected="b",
        options=[QuestionOption(id="a", text="Redis"), QuestionOption(id="b", text="Kafka")],
    )
    provider = FakeProvider()
    assert grade_answer(challenge, answer, provider).correct is expected
    assert provider.calls == 0


def test_short_text_matches_leniently_before_asking_a_model():
    challenge = Challenge(id="q", type="short_text", prompt="?", expected="C#")
    provider = FakeProvider(verdict=False)
    assert grade_answer(challenge, "c#", provider).correct is True
    assert grade_answer(challenge, "It was C#.", provider).correct is True
    assert provider.calls == 0


def test_short_text_falls_back_to_the_provider_when_wording_differs():
    challenge = Challenge(id="q", type="short_text", prompt="?", expected="C sharp")
    provider = FakeProvider(verdict=True)
    assert grade_answer(challenge, "the dotnet language", provider).correct is True
    assert provider.calls == 1


def test_free_text_always_uses_the_provider():
    challenge = Challenge(id="q", type="free_text", prompt="?", expected="anything")
    provider = FakeProvider(verdict=True)
    assert grade_answer(challenge, "a thoughtful answer", provider).correct is True
    assert provider.calls == 1


def test_blank_answers_are_rejected_without_a_model_call():
    challenge = Challenge(id="q", type="free_text", prompt="?", expected="x")
    provider = FakeProvider()
    assert grade_answer(challenge, "   ", provider).correct is False
    assert provider.calls == 0


# ------------------------------------------------------- config validity ---


def test_invalid_question_configurations_are_rejected():
    with pytest.raises(ValueError):
        Challenge(id="q", type="number", prompt="?", expected="seven")
    with pytest.raises(ValueError):
        Challenge(id="q", type="yes_no", prompt="?", expected="maybe")
    with pytest.raises(ValueError):
        Challenge(
            id="q",
            type="multiple_choice",
            prompt="?",
            expected="z",
            options=[QuestionOption(id="a", text="A"), QuestionOption(id="b", text="B")],
        )


def test_contact_validation():
    ContactLink(id="c", label="Email", kind="email", value="a@b.com")
    ContactLink(id="c", label="Site", kind="url", value="https://example.com")

    with pytest.raises(ValueError):
        ContactLink(id="c", label="Email", kind="email", value="not-an-email")
    with pytest.raises(ValueError):
        ContactLink(id="c", label="Site", kind="url", value="example.com")


def test_footer_hides_disabled_contacts_and_keeps_order():
    footer = Footer(
        contacts=[
            ContactLink(id="b", label="B", kind="url", value="https://b.com", order=2),
            ContactLink(id="a", label="A", kind="url", value="https://a.com", order=1),
            ContactLink(
                id="c", label="C", kind="url", value="https://c.com", order=3, enabled=False
            ),
        ]
    )
    assert [c.label for c in footer.visible_contacts()] == ["A", "B"]


# ------------------------------------------------ local processor intact ---


def test_local_provider_answers_without_any_network_call():
    from app.llm.base import Passage

    provider = LocalProvider(embed_fn=None)
    answer = provider.generate_answer(
        "what?", [Passage(text="# Heading\n\nSome content.", document_id="d", filename="f.md")]
    )
    assert "Some content." in answer.text
    assert "# Heading" not in answer.text  # markdown is tidied for display
    assert answer.cited == [0]


def test_local_provider_grades_by_word_overlap_without_embeddings():
    provider = LocalProvider(embed_fn=None, similarity_threshold=0.5)
    assert provider.evaluate_answer("?", "hospitality and graphic design",
                                    "graphic design and hospitality").correct is True
    assert provider.evaluate_answer("?", "hospitality and graphic design",
                                    "marine biology").correct is False


EXPLAINED = "The mix is deliberate: hospitality shapes how guests are treated."


@pytest.mark.parametrize(
    "challenge, right, wrong",
    [
        (Challenge(id="y", type="yes_no", prompt="?", expected="yes", explanation=EXPLAINED), "yes", "no"),
        (Challenge(id="n", type="number", prompt="?", expected="4", explanation=EXPLAINED), "4", "9"),
        (
            Challenge(
                id="m", type="multiple_choice", prompt="?", expected="b", explanation=EXPLAINED,
                options=[QuestionOption(id="a", text="Art"), QuestionOption(id="b", text="Business")],
            ),
            "b",
            "a",
        ),
        (Challenge(id="s", type="short_text", prompt="?", expected="business", explanation=EXPLAINED), "business", "zzz"),
    ],
)
def test_the_explanation_is_shown_only_after_a_right_answer(challenge, right, wrong):
    """An explanation usually gives the answer away, so a wrong guess never sees it."""
    provider = FakeProvider(verdict=False)
    assert EXPLAINED in grade_answer(challenge, right, provider).feedback
    refused = grade_answer(challenge, wrong, provider)
    assert refused.correct is False
    assert EXPLAINED not in refused.feedback


@pytest.mark.parametrize("verdict", [True, False])
def test_a_model_graded_answer_gets_the_explanation_only_when_right(verdict):
    challenge = Challenge(id="f", type="free_text", prompt="?", expected="x", explanation=EXPLAINED)
    result = grade_answer(challenge, "some attempt", FakeProvider(verdict=verdict))
    assert (EXPLAINED in result.feedback) is verdict


def test_local_provider_quotes_whole_sentences_from_hard_wrapped_text():
    """Markdown wrapped at 80 columns must not end a quote at a line wrap."""
    from app.llm.base import Passage

    text = (
        "Prefer the boring solution until the boring solution actually hurts. Most\n"
        "complexity is added in anticipation of problems that never arrive, and it is\n"
        "much harder to remove a bad abstraction than to add a good one later.\n\n"
        "Read the existing code before writing new code. The fastest way to make a\n"
        "codebase worse is to solve a problem it had already solved somewhere else.\n"
    )
    answer = LocalProvider(embed_fn=None).generate_answer(
        "What is their philosophy on boring solutions?",
        [Passage(text=text, document_id="d", filename="f.md")],
    )
    assert "and it is much harder to remove a bad abstraction" in answer.text
    assert "\nmuch harder" not in answer.text  # the wrap is joined, not shown
    assert "later.\n\nRead the existing code" in answer.text  # paragraphs stay apart


def test_local_provider_keeps_list_items_on_their_own_lines():
    from app.llm.base import Passage

    text = (
        "## Developer Intern\n\n"
        "- Contributed to full-stack web development tasks\n"
        "- Worked independently and as part of a delivery\n"
        "  team on internal tools\n"
        "- Learned to read an unfamiliar codebase quickly\n"
    )
    answer = LocalProvider(embed_fn=None).generate_answer(
        "What did they do as a developer intern?",
        [Passage(text=text, document_id="d", filename="f.md")],
    )
    assert "• Worked independently and as part of a delivery team on internal tools\n" in answer.text
    assert "• Contributed to full-stack web development tasks\n• Worked" in answer.text
    assert "Developer Intern" not in answer.text  # headings aren't quoted


def test_local_provider_reports_no_evidence_rather_than_inventing_wording():
    """With nothing retrieved, the provider reports "unknown" and says nothing.

    Only the RAG layer knows whether "no evidence" means the portfolio lacks
    this or the visitor hasn't unlocked it, so the wording belongs there.
    """
    answer = LocalProvider(embed_fn=None).generate_answer("what?", [])
    assert answer.state == "unknown"
    assert answer.text == ""


def test_local_provider_quotes_the_part_of_a_passage_that_matches():
    from app.llm.base import Passage

    passage = Passage(
        text=(
            "I studied marine biology before moving into software. "
            "My first role was building internal reporting tools. "
            "After that I spent two years on payments infrastructure. "
            "The Spring Lantern project used Kafka for event-driven messaging. "
            "Each service published domain events onto its own topic. "
            "Later I moved into platform work. "
            "Outside of work I run long distances. "
            "I also keep bees."
        ),
        document_id="d",
        filename="f.md",
    )
    answer = LocalProvider(embed_fn=None).generate_answer(
        "What did you use Kafka for?", [passage]
    )
    assert "Kafka" in answer.text
    assert "marine biology" not in answer.text  # too far before the match
    assert "keep bees" not in answer.text       # too far after it


# ------------------------------------------- enable / disable (§8, §11, §19) ---


def test_disabled_tiers_disappear_from_every_guest_path():
    config = build_config()
    config.levels[1].enabled = False  # "two"

    assert "two" not in {lv.id for lv in config.ordered_levels()}
    assert config.level("two") is None
    assert "two" not in resolve_unlocked(config, solved(two=["q1", "q2"]))
    assert "two" not in {
        lv.id for lv in visible_levels(config, resolve_access(config, Progress()))
    }
    with pytest.raises(ChallengeError):
        grade(config, Progress(), "two", "q1", "yes")


def test_admin_still_sees_disabled_tiers():
    """Otherwise you could disable a tier and never turn it back on."""
    config = build_config()
    config.levels[1].enabled = False
    assert "two" in {lv.id for lv in config.all_levels()}


def test_documents_in_a_disabled_tier_become_unretrievable():
    """Disabling is how you take knowledge offline without deleting it."""
    config = build_config()
    progress = solved(two=["q1", "q2"])
    assert "doc2" in allowed(config, progress)

    config.levels[1].enabled = False
    assert "doc2" not in allowed(config, progress)


def test_unassigned_documents_fall_back_to_the_first_enabled_public_tier():
    config = build_config()
    assert config.entry_level_id() == "one"
    config.levels[0].enabled = False
    # No other public tier: unassigned documents stay closed.
    assert config.entry_level_id() is None


def test_disabled_questions_are_hidden_and_stop_counting():
    config = build_config()
    level = config.levels[1]

    assert len(public_challenges(level, Progress())) == 2
    level.challenges[1].enabled = False
    assert [c.id for c in public_challenges(level, Progress())] == ["q1"]
    # Two required, one live: the requirement caps at what exists, so q1 opens it.
    assert "two" in resolve_unlocked(config, solved(two=["q1"]))
    assert "two" not in resolve_unlocked(config, solved(two=["q2"]))


def test_a_disabled_question_cannot_be_answered():
    config = build_config()
    config.levels[1].challenges[0].enabled = False

    with pytest.raises(ChallengeError, match="doesn't exist"):
        grade(config, Progress(), "two", "q1", "yes")


def test_re_enabling_a_question_restores_credit_for_it():
    """Progress is ignored while disabled, not discarded."""
    config = build_config()
    progress = solved(two=["q2"])
    config.levels[1].challenges[1].enabled = False
    assert "two" not in resolve_unlocked(config, progress)

    config.levels[1].challenges[1].enabled = True
    config.levels[1].required_correct = 1
    assert "two" in resolve_unlocked(config, progress)


def test_question_order_controls_display_sequence():
    config = build_config()
    level = config.levels[1]
    level.challenges[0].order, level.challenges[1].order = 2, 1
    assert [c.id for c in public_challenges(level, Progress())] == ["q2", "q1"]


# --------------------------------------------- configurable copy (§5, §20) ---


def test_contact_icon_is_a_free_form_slug_not_an_enum():
    """A platform the icon set doesn't cover must still be configurable."""
    contact = ContactLink(
        id="c", label="Mastodon", kind="url",
        value="https://mastodon.social/@x", icon="mastodon",
    )
    assert contact.icon == "mastodon"

    # Omitting it is fine too.
    assert ContactLink(id="d", label="Site", kind="url", value="https://a.co").icon == ""


def test_branding_copy_defaults_to_blank_so_the_ui_can_fall_back():
    branding = Branding()
    assert branding.chat_placeholder == ""
    assert branding.challenge_prompt == ""
    assert branding.unlock_message == ""
    assert branding.locked_message == ""


def test_config_is_written_as_readable_utf8(tmp_path):
    """The config is documented as hand-editable, so no \\uXXXX escapes."""
    from app.portfolio.models import PortfolioConfig
    from app.portfolio.store import PortfolioStore

    store = PortfolioStore(directory=tmp_path)
    store.save(
        PortfolioConfig(
            branding=Branding(tagline="Explore — deeply", intro="日本語 and “quotes”")
        )
    )

    raw = (tmp_path / "portfolio.json").read_text(encoding="utf-8")
    assert "Explore — deeply" in raw
    assert "日本語" in raw
    assert "\\u" not in raw

    store.invalidate()
    assert store.load().branding.tagline == "Explore — deeply"


def test_branding_copy_round_trips(tmp_path):
    from app.portfolio.models import PortfolioConfig
    from app.portfolio.store import PortfolioStore

    store = PortfolioStore(directory=tmp_path)
    config = PortfolioConfig(
        branding=Branding(
            chat_placeholder="Interrogate me…",
            challenge_prompt="Think you were paying attention?",
            unlock_message="Another layer just opened.",
            locked_message="Not yet.",
        )
    )
    store.save(config)
    store.invalidate()

    reloaded = store.load().branding
    assert reloaded.chat_placeholder == "Interrogate me…"
    assert reloaded.challenge_prompt == "Think you were paying attention?"
    assert reloaded.unlock_message == "Another layer just opened."
    assert reloaded.locked_message == "Not yet."


# --------------------------------------------------- first-run experience ---


class StubStore:
    """Vector store double that returns whatever it was handed.

    Honours `allowed_document_ids` as the real store does, so a locked
    document is only ever returned to a search that was scoped to it.
    """

    def __init__(self, hits=None):
        self.hits = hits or []
        self.last_filter = "unset"

    def query(self, question, top_k=None, allowed_document_ids=None):
        self.last_filter = allowed_document_ids
        if allowed_document_ids is None:
            return self.hits
        allowed = set(allowed_document_ids)
        return [hit for hit in self.hits if hit["document_id"] in allowed]


def stub_hit(document_id: str, text: str = "Relevant material.") -> dict:
    return {
        "id": f"{document_id}:0",
        "text": text,
        "document_id": document_id,
        "filename": f"{document_id}.md",
        "chunk_index": 0,
        "score": 0.62,
    }


def test_empty_portfolio_says_nothing_is_here_not_that_it_is_locked():
    """A fresh install has no documents — that is not the same as 'locked'."""
    from app.rag.query import RAGService

    config = build_config()
    service = RAGService(vector_store=StubStore())
    policy = build_policy(config, FakeRegistry({}), Progress())

    answer = service.query("anything?", policy, config, registry_docs={}).answer
    assert "nothing here" in answer.lower()
    assert "hidden" not in answer.lower()


def test_locked_portfolio_says_locked_not_empty():
    from app.rag.query import RAGService

    config = build_config()
    # The answer exists and is relevant — it just sits in a closed tier.
    service = RAGService(vector_store=StubStore(hits=[stub_hit("doc2")]))
    registry_ = FakeRegistry({"doc2": "two", "doc3": "three"})
    policy = build_policy(config, registry_, Progress())

    reply = service.query(
        "anything?",
        policy,
        config,
        registry_docs={"doc2": {"level_id": "two"}, "doc3": {"level_id": "three"}},
    )
    assert reply.state == "locked"
    assert "haven't opened" in reply.answer.lower()


def test_closed_evidence_names_a_listed_challenge_tier_never_a_private_one():
    from app.rag.query import RAGService

    config = build_config()
    # Every closed tier holds something that matches. Only the listed
    # challenge tier may be named.
    service = RAGService(
        vector_store=StubStore(
            hits=[stub_hit("doc4"), stub_hit("doc6"), stub_hit("doc7"), stub_hit("doc2")]
        )
    )
    policy = build_policy(config, registry(), Progress(), INVITATIONS)

    reply = service.query(
        "anything?",
        policy,
        config,
        {d: {"level_id": lv, "invitation_id": "inv_a" if d == "doc7" else None}
         for d, lv in DOCS.items()},
    )
    assert reply.state == "locked"
    assert "Two" in reply.answer
    for private in ("Secret", "Inner"):
        assert private not in reply.answer
    # The questions offered are that tier's own.
    assert reply.challenge_level_id == "two"
    assert reply.sources == []


def test_private_tiers_alone_never_produce_a_locked_reply():
    from app.rag.query import RAGService

    config = build_config()
    service = RAGService(vector_store=StubStore(hits=[stub_hit("doc4"), stub_hit("doc6")]))
    policy = build_policy(config, registry(), Progress(), INVITATIONS)
    reply = service.query(
        "anything?", policy, config,
        {"doc4": {"level_id": "secret"}, "doc6": {"level_id": "inner"}},
    )
    assert reply.state != "locked"
    assert reply.challenge_level_id is None


def test_locked_is_never_claimed_for_knowledge_that_does_not_exist():
    """'There's more' must be true, not a way to avoid saying no."""
    from app.rag.query import RAGService

    config = build_config()
    service = RAGService(vector_store=StubStore(hits=[]))
    policy = build_policy(config, registry(), Progress())

    reply = service.query(
        "what's your favourite film?", policy, config, {"doc1": {"level_id": "one"}}
    )
    assert reply.state == "unknown"
    assert "don't have" in reply.answer.lower()
    assert reply.challenge_level_id is None


def test_knowledge_mode_without_private_tiers_passes_no_filter():
    """Questions off, nothing private: an unfiltered search, not a wide allow-list."""
    from app.rag.query import RAGService

    config = build_config(levels_enabled=False)
    config.levels = [lv for lv in config.levels if lv.access != "invitation"]
    store = StubStore()
    service = RAGService(vector_store=store)
    policy = build_policy(config, FakeRegistry({"doc1": "one"}), Progress())

    service.query("anything?", policy, config, {"doc1": {}})
    assert store.last_filter is None


def test_portfolio_mode_passes_an_explicit_allow_list():
    from app.rag.query import RAGService

    config = build_config()
    store = StubStore()
    service = RAGService(vector_store=store)
    policy = build_policy(config, registry(), Progress())

    service.query("anything?", policy, config, {"doc1": {}})
    assert store.last_filter == ["doc1", "doc5"]


def test_missing_local_embedder_explains_the_fix_to_the_owner_not_the_visitor():
    from app.llm.factory import clear_provider_error, last_provider_error
    from app.rag.query import RAGService
    from app.rag.vector_store import LocalEmbedderUnavailable

    class BrokenStore(StubStore):
        def query(self, *args, **kwargs):
            raise LocalEmbedderUnavailable(
                "Local embeddings are not installed... "
                "pip install -r backend/requirements-local.txt"
            )

    config = build_config()
    service = RAGService(vector_store=BrokenStore())
    policy = build_policy(config, registry(), Progress())

    clear_provider_error()
    response = service.query("anything?", policy, config, {"doc1": {}})

    # The visitor gets a sentence, not a stack trace or install instructions.
    assert response.state == "error"
    assert "requirements-local.txt" not in response.answer
    assert "try again" in response.answer

    # The owner gets the actual fix, via the log and the console.
    error = last_provider_error()
    assert error is not None and "requirements-local.txt" in error.message
