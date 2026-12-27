"""Anthropic (Claude) provider, through the official `anthropic` SDK.

Same prompts and JSON contract as the OpenAI provider (`prompts.py`). The
Messages API has no JSON mode switch, so the prompt asks for JSON and
`extract_json` reads it tolerantly (a fenced or prose-wrapped object still
counts). The system prompt goes in the top-level `system` field; the
conversation must open with a user turn, so leading assistant turns from the
history are dropped.

Claude has no embeddings API: with this provider, embeddings come from
another provider or the local model (see `ai_config.effective_embedding_provider`).

Request options by model, so an older model chosen with ANTHROPIC_MODEL
is not sent a field it would reject:
  - `output_config.effort = "low"` on models that support effort: short,
    grounded answers do not need long reasoning, and it keeps answers fast.
  - Server-side refusal fallbacks (`fallbacks="default"`, beta) on the
    models that accept them: when the model declines, the API re-runs the
    request on another model in the same call instead of returning nothing.
No sampling parameters (`temperature`) are sent: current models accept
only the defaults.
"""

from __future__ import annotations

from app.llm.base import Answer, GenerationContext, Passage, Verdict
from app.llm.prompts import (
    GRADER_SYSTEM_PROMPT,
    SUMMARY_PROMPT,
    conversation,
    grading_request,
    parse_answer,
    parse_verdict,
    system_prompt,
)

# Room for adaptive thinking plus a short JSON reply. Only what is generated
# is billed, so a generous ceiling costs nothing and avoids truncated JSON.
MAX_TOKENS = 16000

# Models that take `output_config.effort`.
EFFORT_MODELS = frozenset({
    "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5",
    "claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-opus-4-7",
    "claude-opus-4-6", "claude-sonnet-5-5", "claude-sonnet-5", "claude-sonnet-4-6",
    "claude-haiku-5-5",
})
# Models that accept server-side refusal fallbacks (`fallbacks="default"`).
FALLBACK_MODELS = frozenset({
    "claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5",
    "claude-sonnet-5-5",
})
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class ModelDeclined(RuntimeError):
    """The model (and any fallback) declined the request."""


def _anthropic_messages(messages: list[dict]) -> list[dict]:
    """Drop leading assistant turns: the Messages API must open with a user turn."""
    start = 0
    while start < len(messages) and messages[start]["role"] != "user":
        start += 1
    return messages[start:]


def _text(response) -> str:
    """The reply's text blocks, joined. Thinking blocks are skipped."""
    if getattr(response, "stop_reason", None) == "refusal":
        raise ModelDeclined("The model declined this request (stop_reason: refusal).")
    return "".join(
        getattr(block, "text", "") or ""
        for block in (getattr(response, "content", None) or [])
        if getattr(block, "type", "") == "text"
    )


class AnthropicProvider:
    """Answers and grades with a Claude model."""

    name = "anthropic"
    label = "Anthropic"

    def __init__(self, api_key: str, model: str, *, client: object | None = None) -> None:
        self.model = model
        self._client = client
        if self._client is None and api_key:
            try:
                # Imported here so the app (and its tests) load without the SDK.
                from anthropic import Anthropic

                self._client = Anthropic(api_key=api_key, timeout=60, max_retries=1)
            except Exception:
                self._client = None

    @property
    def available(self) -> bool:
        return self._client is not None

    def _create(self, system: str, messages: list[dict]):
        kwargs: dict = {
            "model": self.model,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": _anthropic_messages(messages),
        }
        if self.model in EFFORT_MODELS:
            kwargs["output_config"] = {"effort": "low"}
        if self.model in FALLBACK_MODELS:
            return self._client.beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks="default", **kwargs
            )
        return self._client.messages.create(**kwargs)

    # -- answering -------------------------------------------------------

    def generate_answer(
        self,
        question: str,
        passages: list[Passage],
        context: GenerationContext | None = None,
    ) -> Answer:
        if not self._client:
            return Answer(text="", cited=[])
        response = self._create(
            system_prompt(context), conversation(question, passages, context)
        )
        return parse_answer(_text(response), len(passages))

    # -- summarizing -----------------------------------------------------

    def summarize(self, text: str) -> str | None:
        if not self._client or not text.strip():
            return None
        try:
            response = self._create(
                SUMMARY_PROMPT, [{"role": "user", "content": text[:12000]}]
            )
            return _text(response).strip() or None
        except Exception:
            return None

    # -- grading ---------------------------------------------------------

    def evaluate_answer(self, question: str, expected: str, given: str) -> Verdict:
        if not self._client:
            return Verdict(
                correct=False, feedback="Grading is unavailable right now.", judged=False
            )
        try:
            response = self._create(
                GRADER_SYSTEM_PROMPT,
                [{"role": "user", "content": grading_request(question, expected, given)}],
            )
            return parse_verdict(_text(response))
        except Exception:
            # Never let a grader outage hard-fail the unlock flow.
            return Verdict(
                correct=False,
                feedback="I couldn't grade that just now — please try again.",
                judged=False,
            )
