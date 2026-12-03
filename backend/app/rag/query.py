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

from app.config import settings
from app.llm.base import Answer, GenerationContext, LLMProvider, Passage, Persona
from app.llm.factory import for_visitor, get_provider, record_provider_error
from app.models.schemas import ChatAction, QueryResponse, SourceChunk
from app.portfolio import resources as resource_service
from app.portfolio.models import PortfolioConfig
from app.rag.access import AccessPolicy
from app.rag.conversation import Turn, condense, recent_turns
from app.rag.evidence import TermWeights, assess
from app.rag.vector_store import LocalEmbedderUnavailable, VectorStore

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


def _is_identity_question(question: str) -> bool:
    return bool(_IDENTITY.search(question))


def _candidate_count() -> int:
    """How many chunks to judge: more than are ever used, because the nearest
    few by similarity are not always the best evidence, and judging a few
    more is cheap at portfolio scale."""
    return max(settings.retrieval_top_k * 2, 10)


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
                    snippet=passage.text[:240],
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
    ):
        """The locked level that holds *strong* evidence for this question, if any.

        "There's more of that further in" is only true if there *is* more of
        that further in, so the locked corpus is judged by exactly the same
        evidence rule as an answer. A locked chunk that merely shares a topic
        does not earn the claim, any more than it would earn a quote.

        Nothing retrieved here reaches the visitor or a generator. The text,
        scores, ids, and filenames are all discarded; the only thing that
        survives is *which* level matched, and a visitor can already see every
        non-secret level on the map. Secret levels are excluded outright —
        being unmentionable is the point of them.

        `must_beat` is the evidence score of the best *accessible* answer, when
        there is one. A locked level then only wins if its evidence is better
        by `evidence_locked_margin` — clearly the real answer, not merely
        another decent one.
        """
        if not config or not config.levels_active or policy.unrestricted:
            return None

        fallback = config.entry_level_id()
        levels_by_id = {level.id: level for level in config.levels}
        allowed = set(policy.allowed_document_ids)

        candidates: dict[str, str] = {}
        for doc_id, record in registry_docs.items():
            if doc_id in allowed:
                continue
            level_id = record.get("level_id") or fallback
            level = levels_by_id.get(level_id or "")
            if level is None or level.visibility == "secret":
                continue
            candidates[doc_id] = level.id

        if not candidates:
            return None

        try:
            hits = self.vector_store.query(
                search_query,
                top_k=_candidate_count(),
                allowed_document_ids=list(candidates),
            )
        except Exception:
            # The probe is a courtesy, not the answer. If it fails, fall back
            # to the honest "I don't have that" rather than erroring.
            return None

        hits = [hit for hit in hits if hit.get("document_id") in candidates]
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

    def _gate_level_id(
        self, config: PortfolioConfig, policy: AccessPolicy, locked
    ) -> str | None:
        """Which *unlocked* level's questions open `locked`.

        The challenge to offer belongs to a level the visitor already has, so
        offering it leaks nothing — the locked level's own prompts are never
        sent at all. If the rule points somewhere still closed, there is no
        single next step to hand them and the message stands on its own.
        """
        gate_id = locked.unlock.level_id
        if gate_id and gate_id in policy.unlocked_level_ids:
            return gate_id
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
            search_query or question, question, config, policy, registry_docs
        )

        if locked is not None:
            return self._locked_reply(question, config, policy, locked, started, provider)

        actions = self._actions(config, question, [])

        if actions and resource_service.is_contact_question(question):
            # "How do I reach you" isn't a hole in the portfolio — the owner
            # configured the answer. Apologising for missing knowledge while
            # displaying the very thing asked for reads as a bug.
            return self._respond(
                "If you'd like to get in touch, here are the easiest options:",
                [],
                started,
                provider,
                state="answered",
                actions=actions,
                evidence="contact",
            )

        named = resource_service.named_resources(config, question) if config else []
        if named:
            # "Can I see your LinkedIn?" names the answer. Offer exactly what
            # was named, without claiming the portfolio lacks it.
            return self._respond(
                "Here's where to find that:",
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

        message = (
            "I don't have anything on that in my portfolio — I'd rather say so "
            "than guess."
        )
        if actions:
            message += " There may be more where these lead."
        return self._respond(
            message,
            [],
            started,
            provider,
            state="unknown",
            actions=actions,
            evidence=evidence,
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
        message = (
            f"There's more of that further in — it sits in “{locked.name}”, "
            "which you haven't opened yet. Answer its challenge and ask me "
            "again."
        )
        return self._respond(
            message,
            [],
            started,
            provider,
            state="locked",
            actions=self._actions(config, question, []),
            challenge_level_id=self._gate_level_id(config, policy, locked),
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
    ) -> list[ChatAction]:
        """Resolve resource ids and topic matches into renderable actions.

        A generator can only name ids from the list it was offered; anything
        else is dropped here. Keyword matching backs it up so the local
        processor — which has no generator at all — still offers the right
        link at the right moment.
        """
        if not config:
            return []

        resolved = resource_service.resolve(config, requested_ids)
        if not resolved:
            resolved = resource_service.suggest(config, question)

        return [
            ChatAction(
                type=resource.type,
                label=resource.label,
                icon=resource.icon,
                url=resource.url,
            )
            for resource in resolved
        ]

    def _context(
        self,
        config: PortfolioConfig | None,
        history: list[Turn] | None,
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
            )
            if config
            else Persona()
        )
        return GenerationContext(
            persona=persona,
            history=[(turn.role, turn.content) for turn in recent_turns(history)],
            resources=resource_service.available_resources(config) if config else [],
            name_documents=config.settings.show_sources if config else True,
        )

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
    ) -> QueryResponse:
        return QueryResponse(
            answer=answer,
            sources=sources,
            latency_ms=int((time.perf_counter() - started) * 1000),
            provider=provider,
            state=state,
            actions=actions or [],
            challenge_level_id=challenge_level_id,
            evidence=evidence,
        )

    # -- main entry point ------------------------------------------------

    def query(
        self,
        question: str,
        policy: AccessPolicy,
        config: PortfolioConfig | None = None,
        registry_docs: dict[str, dict] | None = None,
        history: list[Turn] | None = None,
    ) -> QueryResponse:
        started = time.perf_counter()
        provider = get_provider()
        registry_docs = registry_docs or {}
        # Resolved once: the locked-evidence probe has to search the same
        # thing the main retrieval does, or "deeper in" answers a different
        # question than the one that came back empty.
        search_query = condense(question, history)

        if _is_small_talk(question):
            welcome = (
                config.branding.welcome_message
                if config and config.branding.welcome_message
                else "Ask me anything about the documents you've unlocked."
            )
            return self._respond(welcome, [], started, provider.name, state="greeting")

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

        try:
            hits = self.vector_store.query(
                search_query,
                top_k=_candidate_count(),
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

        # Judge what came back: strong evidence is quoted or generated from;
        # weak evidence (sharing a topic or a generic word) never is.
        judged = assess(hits, [question, search_query], self._term_weights(hits))
        strong = [e for e in judged if e.strong][: settings.retrieval_top_k]
        # Who writes the answer; chosen right before the call so the daily AI
        # cap counts only calls that are actually made.
        generator: LLMProvider | None = None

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
            locked = self._locked_evidence_level(
                search_query, question, config, policy, registry_docs,
                must_beat=strong[0].rank,
            )
            if locked is not None:
                return self._locked_reply(
                    question, config, policy, locked, started, provider.name
                )
            chosen = strong
            evidence_state = "strong"
        else:
            # Nothing here answers it. If a locked level clearly does, say so
            # — that beats both a weak quote and a flat "I don't know".
            locked = self._locked_evidence_level(
                search_query, question, config, policy, registry_docs
            )
            if locked is not None:
                return self._locked_reply(
                    question, config, policy, locked, started, provider.name
                )

            # A language model can read borderline passages and decide for
            # itself; the local processor can only quote, so it never gets
            # them. Anything below the noise floor goes to neither.
            nearby = [
                e for e in judged if e.semantic >= settings.retrieval_min_score
            ][: settings.retrieval_top_k]
            if nearby and _can_judge(provider):
                # Past the daily AI cap this comes back as the local
                # processor, which cannot judge, so the answer is "unknown".
                generator = for_visitor(provider)
            if not (nearby and generator is not None and _can_judge(generator)):
                return self._unknown_reply(
                    question,
                    config,
                    policy,
                    registry_docs,
                    started,
                    provider.name,
                    search_query,
                    evidence="weak" if nearby else "none",
                    probed=True,
                )
            chosen = nearby
            evidence_state = "weak"

        levels = self._level_lookup(config, registry_docs)
        display_names = {
            doc_id: record.get("display_name") or record.get("filename", "")
            for doc_id, record in registry_docs.items()
        }
        passages = self._to_passages([e.hit for e in chosen], levels, display_names)

        generator = generator or for_visitor(provider)
        answered_by = generator.name
        try:
            answer: Answer = generator.generate_answer(
                question, passages, self._context(config, history)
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
                    LocalProvider.name, search_query, evidence="weak", probed=True,
                )
            answer = LocalProvider().generate_answer(question, passages)
            answered_by = LocalProvider.name

        # The generator read the evidence and said it doesn't answer the
        # question. Trust that over the retrieval scores, and say the honest
        # thing — with no citations, since nothing was actually used.
        if answer.state == "unknown" or not answer.text.strip():
            return self._unknown_reply(
                question,
                config,
                policy,
                registry_docs,
                started,
                answered_by,
                search_query,
                evidence="weak",
            )

        cited = [passages[i] for i in answer.cited if 0 <= i < len(passages)]
        # An answer that cites nothing still shows where it could have come from.
        return self._respond(
            answer.text,
            self._sources(cited or passages),
            started,
            answered_by,
            state="answered",
            actions=self._actions(config, question, answer.resources),
            evidence=evidence_state,
        )

    def retrieve_for_grading(
        self, question: str, policy: AccessPolicy, top_k: int = 3
    ) -> list[dict]:
        """Retrieval used by challenge grading; obeys the same access policy."""
        return self.vector_store.query(
            question, top_k=top_k, allowed_document_ids=policy.filter_for_store()
        )
