"""Providers that speak the OpenAI chat-completions API (Mode A).

One class serves three providers, differing only in where requests go:

    openai             api.openai.com (the SDK default)
    gemini             Google's OpenAI-compatible endpoint
    openai_compatible  any other base URL: DeepSeek, Groq, Mistral,
                       OpenRouter, a local Ollama or LM Studio...

The prompts and the JSON reply contract live in `prompts.py` and are shared
with the Anthropic provider.

Some compatible servers reject `response_format={"type": "json_object"}`.
For providers built with `json_mode_fallback`, a request refused because of
it is retried once without it, and the provider stops asking for it; the
prompt still asks for JSON and `extract_json` reads it tolerantly. OpenAI
itself is called exactly as before, with no retry.
"""

from __future__ import annotations

import logging
import re

from openai import OpenAI

from app.llm.base import Answer, GenerationContext, Passage, Verdict
from app.llm.drafts import DraftReader
from app.llm.prompts import (
    GRADER_SYSTEM_PROMPT,
    SUMMARY_PROMPT,
    conversation,
    grading_request,
    parse_answer,
    parse_verdict,
    system_prompt,
)

log = logging.getLogger("uvicorn.error")

JSON_MODE = {"type": "json_object"}
# The SDK waits ten minutes and tries three times by default. A few visitors
# during an outage would then hold every worker thread, and the site with them.
TIMEOUT_SECONDS = 45
MAX_RETRIES = 1
# The most one reply may cost, whatever a visitor asks for. Far above a real
# answer; reasoning models also spend it on thinking.
MAX_OUTPUT_TOKENS = 4000
_JSON_MODE_ERROR = re.compile(r"response_format|json", re.IGNORECASE)


def rejects_json_mode(exc: BaseException) -> bool:
    """Whether a failed request was refused because of `response_format`.

    Status 400 or 422 with a message that names it; anything else is a real
    failure and is not retried.
    """
    status = getattr(exc, "status_code", None)
    return status in (400, 422) and bool(_JSON_MODE_ERROR.search(str(exc)))


class OpenAIProvider:
    """Answers and grades through an OpenAI-style chat-completions API."""

    name = "openai"
    label = "OpenAI"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str | None = None,
        name: str | None = None,
        label: str | None = None,
        json_mode_fallback: bool = False,
        client: object | None = None,
    ) -> None:
        self.model = model
        if name:
            self.name = name
        if label:
            self.label = label
        self.base_url = base_url
        self._json_mode = True
        self._json_mode_fallback = json_mode_fallback
        self._client = client
        if self._client is None and api_key:
            try:
                # Never construct with api_key=None: the SDK would fall back
                # to OPENAI_API_KEY and send that key to a third-party URL.
                if base_url:
                    self._client = OpenAI(
                        api_key=api_key,
                        base_url=base_url,
                        timeout=TIMEOUT_SECONDS,
                        max_retries=MAX_RETRIES,
                    )
                else:
                    self._client = OpenAI(
                        api_key=api_key, timeout=TIMEOUT_SECONDS, max_retries=MAX_RETRIES
                    )
            except Exception:
                self._client = None

    @property
    def available(self) -> bool:
        return self._client is not None

    # -- one request -----------------------------------------------------

    def _complete(self, *, json_mode: bool, **kwargs):
        """One chat completion, in JSON mode when asked and still supported."""
        # OpenAI's newer models only accept the first name, other servers the second.
        kwargs["max_tokens" if self.base_url else "max_completion_tokens"] = MAX_OUTPUT_TOKENS
        if json_mode and self._json_mode:
            try:
                return self._client.chat.completions.create(
                    response_format=JSON_MODE, **kwargs
                )
            except Exception as exc:
                if not (self._json_mode_fallback and rejects_json_mode(exc)):
                    raise
                # Remember it: every later request would fail the same way.
                self._json_mode = False
                log.info(
                    "%s refused response_format; asking for JSON in the prompt instead.",
                    self.label,
                )
        return self._client.chat.completions.create(**kwargs)

    # -- answering -------------------------------------------------------

    def _messages(
        self, question: str, passages: list[Passage], context: GenerationContext | None
    ) -> list[dict]:
        """System rules, a little recent conversation, then this turn."""
        return [{"role": "system", "content": system_prompt(context)}] + conversation(
            question, passages, context
        )

    def generate_answer(
        self,
        question: str,
        passages: list[Passage],
        context: GenerationContext | None = None,
    ) -> Answer:
        if not self._client:
            return Answer(text="", cited=[])
        request = dict(
            json_mode=True,
            model=self.model,
            # The owner's own words, not a new way to put them.
            temperature=0.0 if context and (context.exact or context.serious) else 0.3,
            messages=self._messages(question, passages, context),
        )
        if context and context.on_draft:
            reader = DraftReader(context.on_draft)
            for chunk in self._complete(stream=True, **request):
                if chunk.choices:
                    reader.feed(chunk.choices[0].delta.content or "")
            return parse_answer(reader.raw, len(passages))
        response = self._complete(**request)
        return parse_answer(response.choices[0].message.content or "", len(passages))

    # -- summarizing -----------------------------------------------------

    def summarize(self, text: str) -> str | None:
        if not self._client or not text.strip():
            return None
        try:
            response = self._complete(
                json_mode=False,
                model=self.model,
                temperature=0.3,
                messages=[
                    {"role": "system", "content": SUMMARY_PROMPT},
                    {"role": "user", "content": text[:12000]},
                ],
            )
            return (response.choices[0].message.content or "").strip() or None
        except Exception:
            return None

    # -- grading ---------------------------------------------------------

    def evaluate_answer(self, question: str, expected: str, given: str) -> Verdict:
        if not self._client:
            return Verdict(
                correct=False, feedback="Grading is unavailable right now.", judged=False
            )
        try:
            response = self._complete(
                json_mode=True,
                model=self.model,
                temperature=0.0,
                messages=[
                    {"role": "system", "content": GRADER_SYSTEM_PROMPT},
                    {"role": "user", "content": grading_request(question, expected, given)},
                ],
            )
            return parse_verdict(response.choices[0].message.content or "")
        except Exception:
            # Never let a grader outage hard-fail the unlock flow.
            return Verdict(
                correct=False,
                feedback="I couldn't grade that just now — please try again.",
                judged=False,
            )
