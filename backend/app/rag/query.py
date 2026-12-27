"""Retrieval, access filtering, and answer generation.

The shape of every reply is the same: a message, the sources behind it, and
any actions the visitor can take. What changes between replies is which of
three states the portfolio is in for that question —

    answered  the accessible documents support an answer
    unknown   the portfolio genuinely doesn't contain this
    locked    the portfolio has more, but this visitor hasn't opened it

— and those are three different sentences to say to someone, which is why
they are tracked rather than collapsed into "no results". `locked` is only
ever claimed when the locked corpus actually holds something relevant to the
question asked, so the portfolio never implies depth it doesn't have.

Access filtering happens in the vector search itself (see `access.py`), so
locked chunks are never ranked, never generated from, and can never surface as
a citation.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from app.config import settings
from app.llm.base import Answer, GenerationContext, LLMProvider, Passage, Persona
from app.llm.drafts import Draft
from app.llm.factory import for_visitor, get_provider, record_provider_error
from app.llm.prompts import OWNER_FACTS_NAME
from app.llm.visitor_allowance import VisitorAllowance
from app.models.schemas import ChatAction, QueryResponse, SourceChunk
from app.portfolio import resources as resource_service
from app.portfolio.jokes import (
    language,
    no_answer_message,
    sounds_upset,
    wrong_partner_message,
)
from app.portfolio.models import PortfolioConfig
from app.portfolio.private_names import PrivateNames
from app.portfolio.wording import localized, other_half
from app.rag.access import AccessPolicy
from app.rag.conversation import Turn, condense, is_follow_up, recent_turns
from app.rag.evidence import TermWeights, asks_exactly, assess, same_question
from app.rag.grounding import Sources, keep_supported
from app.rag.length import MAX_ANSWER_CHARS, sentences, shorten
from app.rag.related import readable, related_questions
from app.rag.subject import (
    about,
    asks_for_a_fact,
    brought_up_unasked,
    is_personal,
    is_work,
    names_a_technology,
    person_asked_about,
    wrong_partner_word,
)
from app.rag.vector_store import LocalEmbedderUnavailable, VectorStore

# Fixed replies that go above link buttons, in the visitor's language.
CONTACT_REPLY = {
    "en": "If you'd like to get in touch, here are the easiest options:",
    "zh": "想联系我的话，这几种方式最方便：",
}
# {ways} is the owner's own contact options, e.g. "email or LinkedIn".
DIRECT_REPLY = {
    "en": "That one's better to ask me directly. You can reach me by {ways}:",
    "zh": "这类问题直接问我比较好，可以通过{ways}联系我：",
}
NAMED_REPLY = {
    "en": "Here's where to find that:",
    "zh": "在这里可以看到：",
}

LOCKED_REPLY = {
    "en": (
        "There's more on that in “{name}”, an optional part of this portfolio you haven't "
        "opened yet. Answer its questions and ask me again."
    ),
    "zh": "这个问题的答案在“{name}”里，那一层还没解锁。答对它的问题，再来问我一次吧。",
}

# Short casual/greeting inputs that don't warrant a document retrieval round-trip.
_SMALL_TALK = {
    "hi", "hello", "hey", "yo", "hiya", "howdy",
    "thanks", "thank you", "thx", "ty", "cheers",
    "bye", "goodbye", "see you", "cya",
    "ok", "okay", "cool", "nice", "great",
    "how are you", "how are you?", "who are you", "who are you?",
    "what can you do", "what can you do?", "help",
}


def _is_small_talk(question: str) -> bool:
    normalized = re.sub(r"[^\w\s?]", "", question.strip().lower())
    return normalized in _SMALL_TALK


# "Tell me about yourself" in its common shapes. Matched loosely on purpose:
# the answer it unlocks is only ever the owner's own configured profile.
_IDENTITY = re.compile(
    r"\b(who are you|who is this|about yourself|introduce yourself|"
    r"tell me about you\b|what do you do\s*\??\s*$|who you are)",
    re.IGNORECASE,
)


def _in_english(question: str, config: PortfolioConfig | None) -> str:
    """The other half of a suggested question the owner wrote as "English | 中文".

    Only for a question in Chinese; "" when it isn't one of those.
    """
    if not config or language(question) != "zh":
        return ""
    written = [*config.branding.suggested_questions]
    for level in config.levels:
        written += level.suggested_questions
    return next((half for text in written if (half := other_half(text, question))), "")


def _is_identity_question(question: str) -> bool:
    return bool(_IDENTITY.search(question))


def _candidate_count(person: str | None = None) -> int:
    """How many chunks to judge: more than are ever used, because the nearest
    few by similarity are not always the best evidence, and judging a few
    more is cheap at portfolio scale. More again for a question about someone
    close to the owner, since most of the nearest are about the owner."""
    return max(settings.retrieval_top_k * 2, 10) * (4 if person else 1)


# How many passages a model reads for a question in another language than the
# documents: the words can't match then, so the ranking is less sure.
_ACROSS_LANGUAGES = 8


class _Live:
    """Passes an answer on while it is written, one checked sentence at a time.

    The visitor must not read something that is then taken back, so a sentence
    goes out only when it is whole and its figures and names are supported.
    The finished reply is what counts; this is a preview of it.
    """

    def __init__(self, show: Callable[[str], None], sources: Sources, unwanted: Callable[[str], bool]) -> None:
        self._show = show
        self._sources = sources
        self._unwanted = unwanted
        self._taken = 0
        self._text = ""
        self._over = False

    def __call__(self, draft: Draft) -> None:
        if draft.state != "answered" or self._over:
            return
        whole = sentences(draft.text)
        if not draft.finished:
            # A closing quote or bracket may still follow.
            whole = whole[:-1]
        kept = "".join(part for part in whole[self._taken :] if self._sources.support(part))
        self._taken = max(self._taken, len(whole))
        text = self._text + kept
        shown = resource_service.without_link_markup(text).strip()
        if self._unwanted(shown) or len(shown) > MAX_ANSWER_CHARS:
            self._over = True
        elif kept.strip():
            self._text = text
            self._show(shown)


def _can_judge(provider) -> bool:
    """Whether the provider reads evidence and can decline — i.e. a model.

    The local processor cannot tell a relevant passage from a nearby one; it
    can only quote. Borderline evidence therefore goes only to a model, which
    is instructed to report "unknown" when the evidence doesn't answer.
    """
    return getattr(provider, "name", "local") != "local"


class RAGService:
    """Retrieval, access filtering, and answer generation.

    The service is deliberately unaware of the UI: it takes a question and an
    `AccessPolicy`, and returns an answer with the sources actually used.
    """

    def __init__(self, vector_store: VectorStore | None = None) -> None:
        self.vector_store = vector_store or VectorStore()

    # -- helpers ---------------------------------------------------------

    def _level_lookup(
        self, config: PortfolioConfig | None, registry_docs: dict[str, dict]
    ) -> dict[str, tuple[str | None, str | None]]:
        """document_id -> (level_id, level_name) for source labelling."""
        if not config:
            return {}
        names = {level.id: level.name for level in config.levels}
        fallback = config.entry_level_id()
        lookup: dict[str, tuple[str | None, str | None]] = {}
        for doc_id, record in registry_docs.items():
            level_id = record.get("level_id") or fallback
            lookup[doc_id] = (level_id, names.get(level_id or ""))
        return lookup

    def _to_passages(
        self,
        hits: list[dict],
        levels: dict[str, tuple[str | None, str | None]],
        display_names: dict[str, str],
    ) -> list[Passage]:
        passages = []
        for hit in hits:
            level_id, level_name = levels.get(hit["document_id"], (None, None))
            passages.append(
                Passage(
                    text=hit["text"],
                    document_id=hit["document_id"],
                    filename=display_names.get(hit["document_id"], hit["filename"]),
                    score=hit.get("score"),
                    level_id=level_id,
                    level_name=level_name,
                    section=hit.get("section") or "",
                )
            )
        return passages

    def _term_weights(self, hits: list[dict]) -> TermWeights:
        """IDF over the whole index when the store can provide it.

        A store that can't (a test double) gets weights from the hits
        themselves — coarser, but the same rule.
        """
        from_store = getattr(self.vector_store, "term_weights", None)
        if from_store is not None:
            try:
                return from_store()
            except Exception:
                pass
        return TermWeights.from_texts([hit.get("text", "") for hit in hits])

    def _sources(self, passages: list[Passage]) -> list[SourceChunk]:
        """Deduplicate passages into one source card per document."""
        sources: list[SourceChunk] = []
        seen: set[str] = set()
        for passage in passages:
            if passage.document_id in seen:
                continue
            seen.add(passage.document_id)
            sources.append(
                SourceChunk(
                    document_id=passage.document_id,
                    filename=passage.filename,
                    snippet=resource_service.without_link_markup(passage.text)[:240],
                    score=passage.score,
                    level_id=passage.level_id,
                    level_name=passage.level_name,
                )
            )
        return sources

    # -- conversational state --------------------------------------------

    def _locked_evidence_level(
        self,
        search_query: str,
        question: str,
        config: PortfolioConfig | None,
        policy: AccessPolicy,
        registry_docs: dict[str, dict],
        must_beat: float | None = None,
        person: str | None = None,
    ):
        """The closed tier that holds *strong* evidence for this question, if any.

        "There's more of that further in" is only true if there *is* more of
        that further in, so the locked corpus is judged by exactly the same
        evidence rule as an answer. A locked chunk that merely shares a topic
        does not earn the claim, any more than it would earn a quote.

        Nothing retrieved here reaches the visitor or a generator. The text,
        scores, ids, and filenames are all discarded; the only thing that
        survives is *which* tier matched, and only listed challenge tiers are
        probed — tiers any visitor can already see and choose to explore.
        Invitation tiers, unlisted tiers, and documents meant for one
        invitation are excluded outright: being unmentionable is the point of
        them.

        `must_beat` is the evidence score of the best *accessible* answer, when
        there is one. A locked level then only wins if its evidence is better
        by `evidence_locked_margin` — clearly the real answer, not merely
        another decent one.
        """
        if not config or not config.levels_active or policy.unrestricted:
            return None

        fallback = config.entry_level_id()
        explorable = {
            level.id: level
            for level in config.ordered_levels()
            if level.access == "challenge" and level.listed and level.gate_challenges()
        }
        allowed = set(policy.allowed_document_ids)

        candidates: dict[str, str] = {}
        for doc_id, record in registry_docs.items():
            if doc_id in allowed or record.get("invitation_id"):
                continue
            level = explorable.get(record.get("level_id") or fallback or "")
            if level is None or level.id in policy.unlocked_level_ids:
                continue
            candidates[doc_id] = level.id

        if not candidates:
            return None

        try:
            hits = self.vector_store.query(
                search_query,
                top_k=_candidate_count(person),
                allowed_document_ids=list(candidates),
            )
        except Exception:
            # The probe is a courtesy, not the answer. If it fails, fall back
            # to the honest "I don't have that" rather than erroring.
            return None

        hits = about(person, [hit for hit in hits if hit.get("document_id") in candidates])
        judged = assess(hits, [question, search_query], self._term_weights(hits))
        bar = None if must_beat is None else must_beat + settings.evidence_locked_margin
        matched = {
            candidates[e.hit["document_id"]]
            for e in judged
            if e.strong and (bar is None or e.rank >= bar)
        }
        return next(
            (level for level in config.ordered_levels() if level.id in matched),
            None,
        )

    def _gate_level_id(self, locked) -> str | None:
        """The tier whose questions open `locked`: the tier itself.

        Its questions are public by design — they are how a visitor explores
        it — so offering them leaks nothing about its documents.
        """
        if locked.access == "challenge" and locked.gate_challenges():
            return locked.id
        return None

    def _unknown_reply(
        self,
        question: str,
        config: PortfolioConfig | None,
        policy: AccessPolicy,
        registry_docs: dict[str, dict],
        started: float,
        provider: str,
        search_query: str | None = None,
        evidence: str = "none",
        probed: bool = False,
        serious: bool = False,
        must_beat: float | None = None,
        about_a_skill: bool = False,
    ) -> QueryResponse:
        """Say either "I don't have that" or "that's deeper in" — never both.

        Which of the two depends on whether the locked corpus actually holds
        an answer, so that a question the portfolio simply cannot answer is
        never dressed up as hidden depth.

        Naming a locked level is safe: the visitor can already see it on the
        map, and a name reveals no document content.

        "Who are you?" is the one question the owner answers directly in
        configuration, so when nothing retrieved answers it, the owner's own
        headline and bio do — quoted, not paraphrased, like a contact offer.
        """
        profile = self._profile_reply(question, config)
        if profile:
            return self._respond(
                profile, [], started, provider, state="answered", evidence="profile"
            )

        # `probed` means the caller already searched the locked corpus.
        locked = None if probed else self._locked_evidence_level(
            search_query or question, question, config, policy, registry_docs, must_beat=must_beat
        )

        if locked is not None:
            return self._locked_reply(question, config, policy, locked, started, provider)

        actions = self._actions(config, question, [])

        direct = resource_service.is_direct_question(question)
        # Someone upset about their pay gets the kind line, not a sales pitch.
        if (
            actions
            and resource_service.is_contact_question(question)
            and not (direct and sounds_upset(question))
        ):
            # "How do I reach you" isn't a hole in the portfolio — the owner
            # configured the answer. Apologising for missing knowledge while
            # displaying the very thing asked for reads as a bug.
            return self._respond(
                self._direct_text(question, config)
                if direct
                else CONTACT_REPLY[language(question)],
                [],
                started,
                provider,
                # Pointing at the owner isn't knowing their salary: that stays
                # "unknown", so it still shows up as a gap in the console.
                state="unknown" if direct else "answered",
                actions=actions,
                evidence=evidence if direct else "contact",
            )

        named = resource_service.named_resources(config, question) if config else []
        if named:
            # "Can I see your LinkedIn?" names the answer. Offer exactly what
            # was named, without claiming the portfolio lacks it.
            return self._respond(
                NAMED_REPLY[language(question)],
                [],
                started,
                provider,
                state="answered",
                actions=[
                    ChatAction(type=r.type, label=r.label, icon=r.icon, url=r.url)
                    for r in named
                ],
                evidence="contact",
            )

        settings_model = config.settings if config else None
        if (
            settings_model
            and settings_model.unlisted_skill_reply
            and (about_a_skill or names_a_technology(question))
        ):
            return self._respond(
                localized(settings_model.unlisted_skill_reply, language(question)),
                [],
                started,
                provider,
                # Still a gap: the owner may want to write about it.
                state="unknown",
                actions=actions,
                evidence=evidence,
            )
        message = no_answer_message(
            question,
            has_links=bool(actions),
            jokes_enabled=(settings_model.jokes_enabled if settings_model else True) and not serious,
            jokes=settings_model.jokes if settings_model else [],
        )
        return self._respond(
            message,
            [],
            started,
            provider,
            state="unknown",
            actions=actions,
            evidence=evidence,
        )

    def _direct_text(self, question: str, config: PortfolioConfig) -> str:
        """"Ask me directly", naming the contact options the owner configured."""
        lang = language(question)
        reach = resource_service.ways_to_reach(config)
        if lang == "zh":
            # Chinese sets Latin names off with spaces.
            ways = "或".join("邮箱" if r.type == "contact" else f" {r.label} " for r in reach)
        else:
            ways = " or ".join("email" if r.type == "contact" else r.label for r in reach)
        return DIRECT_REPLY[lang].format(ways=ways)

    def _wrong_partner_reply(
        self,
        question: str,
        config: PortfolioConfig | None,
        history: list[Turn] | None,
        started: float,
        provider: str,
    ) -> QueryResponse | None:
        """The fixed reply to "your husband" when the owner's partner is a she.

        None when the owner hasn't said, or nothing is wrong. Uses no model.
        """
        partner = config.settings.partner_pronoun if config else ""
        found = wrong_partner_word(question, partner, history)
        if not found or sounds_upset(question):
            return None
        word, _ = found
        return self._respond(
            wrong_partner_message(
                question,
                word,
                partner=partner,
                joking=config.settings.jokes_enabled and config.settings.tone != "professional",
                jokes=config.settings.jokes,
            ),
            [],
            started,
            provider,
            state="answered",
            evidence="correction",
        )

    def _quoted_reply(
        self,
        question: str,
        config: PortfolioConfig | None,
        hits: list[dict],
        registry_docs: dict[str, dict],
        history: list[Turn] | None,
        started: float,
        provider: str,
    ) -> QueryResponse | None:
        """The owner's own answer, word for word, when the question is one they
        already answered under that very heading. Uses no model: nothing it
        could write would be more accurate.

        `hits` are the passages this visitor may read. None when the answer
        runs over several passages, or the visitor sounds upset and needs a
        kind word with it.
        """
        if sounds_upset(question):
            return None
        same_as = same_question if is_personal(question, history) else asks_exactly
        same = [hit for hit in hits if same_as(question, hit.get("section") or "")]
        if not same:
            return None
        best = same[0]
        place = (best["document_id"], best.get("section"))
        if sum((hit["document_id"], hit.get("section")) == place for hit in hits) > 1:
            return None
        names = {
            doc_id: record.get("display_name") or record.get("filename", "")
            for doc_id, record in registry_docs.items()
        }
        cited = self._to_passages([best], self._level_lookup(config, registry_docs), names)
        return self._respond(
            resource_service.without_link_markup(best["text"].strip()),
            self._sources(cited),
            started,
            provider,
            state="answered",
            actions=self._actions(config, question, [], cited),
            evidence="quoted",
            related=readable(
                question,
                related_questions(question, hits, {best.get("section") or ""}, history),
                translated=[],
                covered=set(),
            ),
        )

    def _sensitive_reply(
        self,
        question: str,
        config: PortfolioConfig | None,
        started: float,
        provider: str,
    ) -> QueryResponse | None:
        """The fixed reply to a question about pay, notice, hiring or a CV.

        None when it isn't one, when there is no contact to point at, or when
        the visitor sounds upset and needs a kind word more than a link.
        """
        if (
            not config
            or not resource_service.is_sensitive_question(question)
            or sounds_upset(question)
            or not resource_service.ways_to_reach(config)
        ):
            return None
        return self._respond(
            self._direct_text(question, config),
            [],
            started,
            provider,
            # Still "unknown", so the owner sees who asked in the console.
            state="unknown",
            actions=self._actions(config, question, []),
            evidence="contact",
        )

    def _locked_reply(
        self,
        question: str,
        config: PortfolioConfig,
        policy: AccessPolicy,
        locked,
        started: float,
        provider: str,
    ) -> QueryResponse:
        lang = language(question)
        return self._respond(
            LOCKED_REPLY[lang].format(name=localized(locked.name, lang)),
            [],
            started,
            provider,
            state="locked",
            actions=self._actions(config, question, []),
            challenge_level_id=self._gate_level_id(locked),
            evidence="locked",
        )

    def _profile_reply(self, question: str, config: PortfolioConfig | None) -> str:
        """The owner's own introduction, for an identity question, if they wrote one.

        Only the owner's configured words are used, verbatim; with no
        headline and no bio there is nothing to say and the normal
        unknown/locked reply follows.
        """
        if not config or not _is_identity_question(question):
            return ""
        owner = config.owner
        if not (owner.headline.strip() or owner.bio.strip()):
            return ""
        opening = f"I'm {owner.name.strip()}" if owner.name.strip() else ""
        if owner.headline.strip():
            opening = (
                f"{opening} — {owner.headline.strip()}" if opening else owner.headline.strip()
            )
        parts = [f"{opening.rstrip('.')}." if opening else "", owner.bio.strip()]
        return " ".join(part for part in parts if part)

    def _actions(
        self,
        config: PortfolioConfig | None,
        question: str,
        requested_ids: list[str],
        cited: list[Passage] | None = None,
    ) -> list[ChatAction]:
        """Resolve resource ids and topic matches into renderable actions.

        Links written in the `cited` passages come first: they are about this
        answer, while the contacts are about the owner.

        A generator can only name ids from the list it was offered; anything
        else is dropped here. Keyword matching backs it up so the local
        processor — which has no generator at all — still offers the right
        link at the right moment.
        """
        if not config:
            return []

        resolved = resource_service.resolve(config, requested_ids)
        if not resolved or resource_service.is_contact_question(question):
            # A question for the owner gets every way to reach them, even if
            # the generator only thought of one.
            resolved += resource_service.suggest(config, question)

        links = resource_service.passage_links([p.text for p in cited or []])
        labels = {link.label.casefold() for link in links}
        by_url: dict[str, resource_service.Resource] = {}
        # Two "GitHub" buttons say nothing about which is which: the project's
        # own repository wins over the profile.
        for resource in links + [r for r in resolved if r.label.casefold() not in labels]:
            by_url.setdefault(resource_service.same_url(resource.url), resource)

        return [
            ChatAction(
                type=resource.type,
                label=resource.label,
                icon=resource.icon,
                url=resource.url,
            )
            for resource in by_url.values()
        ]

    @staticmethod
    def _asks_for_contact(question: str, config: PortfolioConfig) -> bool:
        """Whether the owner's links are the answer, with no model needed."""
        return resource_service.is_contact_question(question) or bool(
            resource_service.named_resources(config, question)
        )

    def _may_joke(self, question: str, config: PortfolioConfig | None) -> bool:
        """Whether this question may get a joke instead of a grounded answer.

        The model decides whether it is a light question about everyday life;
        this only rules out what it should never be asked to joke about.
        """
        return (
            config is not None
            and config.settings.tone != "professional"
            and not sounds_upset(question)
            and not resource_service.is_sensitive_question(question)
            and not self._asks_for_contact(question, config)
        )

    def _context(
        self,
        config: PortfolioConfig | None,
        history: list[Turn] | None,
        *,
        banter: bool = False,
        has_owner_facts: bool = False,
        exact: bool = False,
        serious: bool = False,
        next_questions: list[str] | None = None,
        on_draft: Callable[[Draft], None] | None = None,
    ) -> GenerationContext:
        """Assemble generation context from portfolio configuration."""
        # Site and owner stay separate fields: the site name is where the
        # conversation happens, the owner is who it speaks for. Neither falls
        # back to the other, so a blank owner name stays blank.
        persona = (
            Persona(
                site_name=config.branding.site_name,
                name=config.owner.name,
                headline=config.owner.headline,
                bio=config.owner.bio,
                voice=config.branding.voice,
                tone=config.settings.tone,
            )
            if config
            else Persona()
        )
        return GenerationContext(
            persona=persona,
            history=[(turn.role, turn.content) for turn in recent_turns(history)],
            resources=resource_service.available_resources(config) if config else [],
            name_documents=config.settings.show_sources if config else True,
            banter=banter,
            has_owner_facts=has_owner_facts,
            exact=exact,
            serious=serious,
            next_questions=next_questions or [],
            on_draft=on_draft,
        )

    @staticmethod
    def _from_front_tier(
        hit: dict, config: PortfolioConfig | None, registry_docs: dict[str, dict]
    ) -> bool:
        """Whether a passage is from the first tier of a portfolio that has several."""
        if not config or not config.levels_active or len(config.levels) < 2:
            return False
        front = config.entry_level_id()
        record = registry_docs.get(hit.get("document_id", ""), {})
        return front is not None and (record.get("level_id") or front) == front

    @staticmethod
    def _known_names(config: PortfolioConfig | None) -> list[str]:
        """What the prompt says about the owner and their links."""
        if not config:
            return []
        owner, branding = config.owner, config.branding
        links = resource_service.available_resources(config)
        return [owner.name, owner.headline, owner.bio, branding.site_name, *(r.label for r in links)]

    def _respond(
        self,
        answer: str,
        sources: list[SourceChunk],
        started: float,
        provider: str,
        state: str = "answered",
        actions: list[ChatAction] | None = None,
        challenge_level_id: str | None = None,
        evidence: str = "",
        related: list[str] | None = None,
    ) -> QueryResponse:
        return QueryResponse(
            answer=shorten(answer),
            sources=sources,
            latency_ms=int((time.perf_counter() - started) * 1000),
            provider=provider,
            state=state,
            actions=actions or [],
            challenge_level_id=challenge_level_id,
            evidence=evidence,
            related=related or [],
        )

    # -- main entry point ------------------------------------------------

    def query(
        self,
        question: str,
        policy: AccessPolicy,
        config: PortfolioConfig | None = None,
        registry_docs: dict[str, dict] | None = None,
        history: list[Turn] | None = None,
        allowance: VisitorAllowance | None = None,
        on_text: Callable[[str], None] | None = None,
        trace: dict | None = None,
    ) -> QueryResponse:
        """Answer one question.

        `on_text` is called with the answer so far while a model writes it.
        What is returned replaces that: it may be shorter, or say that there
        is no answer after all.

        `trace`, an empty dict, is filled with what the model read and said,
        for the owner to see why. It comes back with the response, so never
        pass one for a visitor.
        """
        names = PrivateNames(config.settings.private_names if config else "")
        lang = language(question)
        response = self._answer(
            question,
            policy,
            config,
            registry_docs,
            history,
            allowance,
            (lambda text: on_text(names.hide(text, lang))) if on_text else None,
            names,
            trace,
        )
        response.trace = trace
        # No passage had the names in it, but the visitor's question might.
        response.answer = names.hide(response.answer, lang)
        return response

    def _answer(
        self,
        question: str,
        policy: AccessPolicy,
        config: PortfolioConfig | None,
        registry_docs: dict[str, dict] | None,
        history: list[Turn] | None,
        allowance: VisitorAllowance | None,
        on_text: Callable[[str], None] | None,
        names: PrivateNames,
        trace: dict | None,
    ) -> QueryResponse:
        started = time.perf_counter()
        provider = get_provider()
        registry_docs = registry_docs or {}
        # Resolved once: the locked-evidence probe has to search the same
        # thing the main retrieval does, or "deeper in" answers a different
        # question than the one that came back empty.
        # A question the owner wrote in both languages is searched for in the
        # one the documents are in.
        search_query = _in_english(question, config) or condense(question, history)
        # "Your wife's favourite actor" must not be answered with the owner's.
        person = person_asked_about(question, history)

        if _is_small_talk(question):
            welcome = (
                localized(config.branding.welcome_message, language(question))
                if config and config.branding.welcome_message
                else "Ask me anything about the documents you've unlocked."
            )
            return self._respond(welcome, [], started, provider.name, state="greeting")

        wrong = self._wrong_partner_reply(question, config, history, started, provider.name)
        if wrong:
            return wrong

        if policy.is_empty:
            # "Nothing unlocked" and "nothing uploaded" look identical to the
            # access layer but mean opposite things to a visitor, so separate
            # them here rather than showing a locked message on an empty site.
            if not registry_docs:
                return self._respond(
                    "There's nothing here to ask about yet — no documents have "
                    "been added to this portfolio.",
                    [],
                    started,
                    provider.name,
                    state="empty",
                )
            return self._unknown_reply(
                question,
                config,
                policy,
                registry_docs,
                started,
                provider.name,
                search_query,
            )

        # Before any search or model call, so nothing in a document can be
        # quoted or paraphrased into an answer about pay.
        sensitive = self._sensitive_reply(question, config, started, provider.name)
        if sensitive:
            return sensitive

        try:
            hits = self.vector_store.query(
                search_query,
                top_k=_candidate_count(person),
                allowed_document_ids=policy.filter_for_store(),
            )
        except Exception as exc:
            # A setup or provider problem (local embeddings not installed, an
            # embedding API rejecting the key), not a question the visitor got
            # wrong. The visitor gets a plain sentence; the owner gets the
            # actual cause in the server log and the console. Nothing about
            # the configuration reaches the browser.
            record_provider_error(
                "local embeddings" if isinstance(exc, LocalEmbedderUnavailable) else "retrieval",
                exc,
            )
            return self._respond(
                "I can't search the portfolio right now — something on the "
                "server side needs attention. Please try again later.",
                [],
                started,
                provider.name,
                state="error",
            )

        # The filter above is the enforcement point. This is the seatbelt:
        # re-check every hit against the same allow-list, so a vector store
        # that ever ignored its `where` clause still could not hand a locked
        # chunk to the generator or to a citation.
        if not policy.unrestricted:
            allowed = set(policy.allowed_document_ids)
            hits = [hit for hit in hits if hit.get("document_id") in allowed]

        hits = [names.hide_in(hit) for hit in about(person, hits)]

        quoted = self._quoted_reply(question, config, hits, registry_docs, history, started, provider.name)
        if quoted:
            return quoted

        # Judge what came back: strong evidence is quoted or generated from;
        # weak evidence (sharing a topic or a generic word) never is.
        judged = assess(hits, [question, search_query], self._term_weights(hits))
        strong = [e for e in judged if e.strong][: settings.retrieval_top_k]
        judging = _can_judge(provider)
        personal = is_personal(question, history)
        # Work is answered plainly. The first tier of several is the
        # professional one, so evidence from there says the same. "Why did you
        # choose it?" is about work when the question before it was.
        follow_up = is_follow_up(question)
        asked_before = next((t.content for t in reversed(history or []) if t.role == "user"), "")
        serious = not personal and (
            is_work(question)
            or follow_up and is_work(asked_before)
            or bool(strong) and self._from_front_tier(strong[0].hit, config, registry_docs)
        )
        # Who writes the answer; chosen right before the call so the daily AI
        # cap counts only calls that are actually made.
        generator: LLMProvider | None = None
        # Someone asking for a fact about the owner's family wants to know it:
        # a joke there would pass for an answer.
        may_joke = not serious and self._may_joke(question, config) and not (
            person and asks_for_a_fact(question)
        )
        owner_facts = config.settings.owner_facts.strip() if config else ""

        if not strong:
            # "Who are you?" is answered by the owner's own profile before any
            # talk of locked levels: it is about them, and they wrote it.
            profile = self._profile_reply(question, config)
            if profile:
                return self._respond(
                    profile, [], started, provider.name, state="answered", evidence="profile"
                )

        if strong:
            # A decent accessible match can still be the wrong answer: "what
            # did they do as a developer intern?" is near a paragraph about
            # being a software developer. If a locked level holds clearly
            # better evidence, the honest reply is that the answer is further
            # in — not a quote of the nearest thing that happens to be open.
            # A model tells the two apart by reading, so at work it gets to
            # answer first: "your biggest weakness" mustn't cost an unlock
            # because a hobby passage uses the same words.
            locked = None if judging and serious else self._locked_evidence_level(
                search_query, question, config, policy, registry_docs,
                must_beat=strong[0].rank, person=person,
            )
            if locked is not None:
                return self._locked_reply(
                    question, config, policy, locked, started, provider.name
                )
            chosen = strong
            evidence_state = "strong"
        else:
            # A language model can read borderline passages and decide for
            # itself; the local processor can only quote, so it never gets
            # them. Anything below the noise floor goes to neither.
            nearby = [
                e for e in judged if e.semantic >= settings.retrieval_min_score
            ][: settings.retrieval_top_k]
            # Nothing here answers it. If a locked level clearly does, say so
            # — that beats both a weak quote and a flat "I don't know". Work
            # questions go to the model first here too.
            asks_first = judging and serious and bool(nearby)
            locked = None if asks_first else self._locked_evidence_level(
                search_query, question, config, policy, registry_docs, person=person
            )
            if locked is not None:
                return self._locked_reply(
                    question, config, policy, locked, started, provider.name
                )

            # With no evidence at all there is still something for a model to
            # do: joke back at a teasing question, or answer from the facts
            # the owner wrote for it. Anything else it says is thrown away.
            worth_asking = nearby or may_joke or (
                owner_facts and not self._asks_for_contact(question, config)
            )
            if worth_asking and judging:
                # Past a daily AI limit this comes back as the local
                # processor, which cannot judge, so the answer is "unknown".
                generator = for_visitor(provider, allowance)
            if generator is None or not _can_judge(generator):
                return self._unknown_reply(
                    question,
                    config,
                    policy,
                    registry_docs,
                    started,
                    provider.name,
                    search_query,
                    evidence="weak" if nearby else "none",
                    probed=not asks_first,
                    serious=serious,
                )
            chosen = nearby
            evidence_state = "weak" if nearby else "none"

        levels = self._level_lookup(config, registry_docs)
        display_names = {
            doc_id: names.hide(record.get("display_name") or record.get("filename", ""))
            for doc_id, record in registry_docs.items()
        }
        generator = generator or for_visitor(provider, allowance)
        answered_by = generator.name
        if _can_judge(generator):
            # It reads and decides, so it also gets the next nearest: the
            # passage that answers isn't always among the ones that match best.
            across = bool(judged) and language(question) != language(judged[0].hit.get("text", ""))
            chosen = [e for e in judged if e.strong or e.semantic >= settings.retrieval_min_score][
                : _ACROSS_LANGUAGES if across else settings.retrieval_top_k
            ]
        passages = self._to_passages([e.hit for e in chosen], levels, display_names)
        # Only a model gets the owner's facts: the local processor would quote
        # them. They go in front, so a visitor can't bury them.
        facts = (
            [Passage(text=owner_facts, document_id="", filename=OWNER_FACTS_NAME)]
            if owner_facts and _can_judge(generator)
            else []
        )
        # The strongest passage's heading is taken to be what gets answered;
        # which ones really were is only known afterwards.
        offered = related_questions(question, hits, {passages[0].section} if passages else set(), history)
        translate = _can_judge(generator) and any(
            language(heading) != language(question) for heading in offered
        )
        # Everything the model was told, and so may repeat.
        sources = Sources(
            [
                *(f"{p.filename}\n{p.section}\n{p.text}" for p in facts + passages),
                *self._known_names(config),
                *(turn.content for turn in history or [] if turn.role == "assistant"),
                *offered,
            ],
            question,
        )

        def unwanted(text: str) -> bool:
            cited_text = "\n".join(f"{p.section}\n{p.text}" for p in passages)
            return bool(facts) and brought_up_unasked(text, owner_facts, cited_text, question, history)

        live = _Live(on_text, sources, unwanted) if on_text and passages else None
        try:
            answer: Answer = generator.generate_answer(
                question,
                facts + passages,
                self._context(
                    config,
                    # With the last topic in view, a small model answers a new
                    # question about work with that topic.
                    None if serious and not follow_up else history,
                    banter=may_joke,
                    has_owner_facts=bool(facts),
                    exact=personal,
                    serious=serious,
                    next_questions=offered if translate else [],
                    on_draft=live,
                ),
            )
        except Exception as exc:
            # A provider failure falls back to quoting the retrieved passage
            # rather than erroring the request — the visitor still gets a
            # grounded answer. It is not silent, though: the failure is logged
            # and shown to the owner in the console, and the response says
            # which provider actually answered.
            from app.llm.local_provider import LocalProvider

            record_provider_error("answer generation", exc)
            if evidence_state != "strong":
                # These passages were only ever for a model to judge. With the
                # model down, quoting them would be exactly the weak-match
                # answer the evidence rule exists to prevent.
                return self._unknown_reply(
                    question, config, policy, registry_docs, started,
                    LocalProvider.name, search_query, evidence=evidence_state,
                    probed=not (judging and serious), serious=serious,
                )
            facts = []
            passages = self._to_passages([e.hit for e in strong], levels, display_names)
            answer = LocalProvider().generate_answer(question, passages)
            answered_by = LocalProvider.name

        if answer.state == "playful" and may_joke and answer.text.strip():
            # A joke claims nothing, so it cites nothing and offers no links.
            return self._respond(
                resource_service.without_link_markup(answer.text),
                [],
                started,
                answered_by,
                state="answered",
                evidence="banter",
            )

        serious = serious or answer.about in ("work", "skill")
        text = answer.text
        if _can_judge(generator) and answered_by == generator.name:
            text = keep_supported(text, sources)
        if trace is not None:
            trace.update(
                read=[f"{p.filename}: {p.section}" for p in passages],
                state=answer.state,
                about=answer.about,
                said=answer.text,
                kept=text,
            )
        used = [i for i in answer.cited if 0 <= i < len(facts) + len(passages)]
        from_facts = any(i < len(facts) for i in used)
        cited = [passages[i - len(facts)] for i in used if i >= len(facts)]
        cited_text = "\n".join(f"{passage.section}\n{passage.text}" for passage in cited)

        # The generator read the evidence and said it doesn't answer the
        # question. Trust that over the retrieval scores, and say the honest
        # thing — with no citations, since nothing was actually used. The same
        # goes for an answer with no evidence behind it, a joke where none was
        # allowed, or the owner's notes in reply to something else.
        if (
            answer.state != "answered"
            or not text.strip()
            or not (passages or from_facts)
            or (facts and brought_up_unasked(text, owner_facts, cited_text, question, history))
        ):
            return self._unknown_reply(
                question,
                config,
                policy,
                registry_docs,
                started,
                answered_by,
                search_query,
                evidence="weak" if passages else "none",
                serious=serious,
                # The model has read what is open. For work, another tier is
                # worth mentioning only when it clearly holds more.
                must_beat=judged[0].rank if serious and judged else None,
                about_a_skill=answer.about == "skill",
            )

        # An answer that cites nothing still shows where it could have come
        # from. The owner's facts are never shown as a source.
        shown = cited if cited or from_facts else passages
        return self._respond(
            resource_service.without_link_markup(text),
            self._sources(shown),
            started,
            answered_by,
            state="answered",
            actions=self._actions(config, question, answer.resources, cited),
            evidence="facts" if from_facts and not cited else evidence_state,
            related=readable(
                question,
                offered,
                answer.next_questions,
                covered={passage.section for passage in cited},
            ),
        )
