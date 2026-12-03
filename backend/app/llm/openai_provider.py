"""OpenAI-backed provider (Mode A).

The system prompt is assembled from structured portfolio data — persona,
evidence, recent turns, offered resources — rather than kept as one long
string with every setting interpolated into it. Each part can then be trimmed
or dropped on its own, and the prompt stays roughly the same size whatever the
owner has configured.

The JSON contract is what keeps the answer honest: citations are passage
numbers, resources are ids from a list we supplied, and `state` is the model's
own report of whether the evidence actually supported an answer.
"""

from __future__ import annotations

import json

from openai import OpenAI

from app.llm.base import Answer, GenerationContext, Passage, Persona, Verdict

# The rules that must hold whatever the portfolio is configured to sound like.
ANSWER_RULES = """You answer as the portfolio owner, in the first person, to a visitor reading their portfolio.

Ground rules:
- Every factual claim must be supported by the numbered evidence below. Never invent a company, project, role, technology, date, metric, achievement, qualification, opinion, motivation, or personal story. The owner profile above is framing, not evidence.
- Write the way someone talks about their own work in conversation: direct, specific, first person. Never write "according to the documents", "based on the uploaded documents", "the provided context states", or anything like it — the visitor cannot see the documents and does not care that they exist.
- Don't open every answer the same way. Answer the question first; skip preambles like "Great question" or restating what was asked.
- If the evidence does not support an answer, set "state" to "unknown" and say so naturally, e.g. "That's not something I've written about here." Do not guess, hedge into a non-answer, or answer a nearby question instead.
- Answer in two to five sentences unless the question genuinely needs more. Do not pad.
- Never mention levels, documents, retrieval, scores, ids, or anything about how this system works.

Respond with a JSON object:
{"answer": "<plain text>", "cited": [<numbers of the evidence passages you actually used>], "state": "answered" | "unknown", "resources": [<ids from the offered list, at most 2>]}
Only cite passages that directly support what you wrote. Only name a resource id when it genuinely helps with this question; otherwise return an empty list. Never write a URL — resource ids are resolved to links elsewhere."""

def persona_block(persona: Persona) -> str:
    """Who is being represented, as labelled facts rather than a role to play.

    Structured on purpose: "You are <site name>" turns a site name into a character
    the model will happily embellish. Labelled fields keep the site, the
    person, and the tone separate, and an unknown name is stated as unknown
    so the model does not supply one.
    """
    lines = ["You are representing the owner of this portfolio."]
    if persona.site_name:
        lines.append(f"Portfolio name: {persona.site_name}")
    if persona.name:
        lines.append(f"Owner name: {persona.name}")
    else:
        lines.append(
            "Owner name: not configured. Do not invent or guess one, and do not "
            "introduce yourself by the portfolio name."
        )
    if persona.headline:
        lines.append(f"Owner headline: {persona.headline}")
    if persona.bio:
        lines.append(f"Owner summary (framing only, not evidence): {persona.bio}")
    if persona.voice:
        lines.append(f"How the owner sounds: {persona.voice}")
    return "\n".join(lines)


SUMMARY_PROMPT = (
    "Summarize the following document in 1-2 sentences (max 60 words). "
    "Describe what it is and what it covers, factually and neutrally. "
    "Do not add information that is not present."
)

GRADER_SYSTEM_PROMPT = """You grade a visitor's answer to a question about a portfolio.
You are given the question, the expected answer, and the visitor's answer.

Judge SEMANTIC equivalence, not wording. The visitor passes when their answer
captures the substance of the expected answer, even if phrased differently,
partially, or informally. Be tolerant of natural language, typos, and brevity.
Fail answers that are empty, off-topic, contradictory, or that merely restate
the question.

NEVER reveal the expected answer in your feedback. When the visitor is wrong,
nudge them toward what to explore without giving it away.

Respond with a JSON object:
{"correct": <true|false>, "confidence": <0.0-1.0>, "feedback": "<one short sentence to the visitor>"}"""


class OpenAIProvider:
    """Generates answers and grades challenges with a configured OpenAI model."""

    name = "openai"

    def __init__(self, api_key: str, model: str) -> None:
        self.model = model
        self._client: OpenAI | None = None
        self._api_key = api_key
        if api_key:
            try:
                self._client = OpenAI(api_key=api_key)
            except Exception:
                self._client = None

    @property
    def available(self) -> bool:
        return self._client is not None

    # -- answering -------------------------------------------------------

    def _evidence(self, passages: list[Passage]) -> str:
        """Number each passage so the model can cite it as [n]."""
        return "\n\n---\n\n".join(
            f"[{i}] ({p.filename})\n{p.text}" for i, p in enumerate(passages, start=1)
        )

    def _system_prompt(self, context: GenerationContext | None) -> str:
        """Assemble the system message from whatever the owner configured."""
        if context is None:
            return ANSWER_RULES

        prompt = persona_block(context.persona) + "\n\n" + ANSWER_RULES
        if context.resources:
            offered = "\n".join(f"- {r.offer_line()}" for r in context.resources)
            prompt += f"\n\nResources you may offer:\n{offered}"
        return prompt

    def _messages(
        self, question: str, passages: list[Passage], context: GenerationContext | None
    ) -> list[dict]:
        """System rules, a little recent conversation, then this turn."""
        messages: list[dict] = [
            {"role": "system", "content": self._system_prompt(context)}
        ]

        # Recent turns go in as real messages so the model resolves "it" and
        # "that project" naturally. Only the last few — the retrieval query is
        # already widened separately, so this is for phrasing, not for search.
        for role, content in (context.history if context else []):
            if role in {"user", "assistant"} and content.strip():
                messages.append({"role": role, "content": content[:1200]})

        messages.append(
            {
                "role": "user",
                "content": (
                    f"Evidence:\n{self._evidence(passages)}\n\nQuestion: {question}"
                ),
            }
        )
        return messages

    def _parse_answer_json(self, content: str, passage_count: int) -> Answer:
        """Read the model's JSON reply, tolerating a non-JSON response."""
        try:
            data = json.loads(content)
            text = str(data["answer"]).strip()
            cited_numbers = data.get("cited", []) or []
            cited = [
                n - 1
                for n in cited_numbers
                if isinstance(n, int) and 1 <= n <= passage_count
            ]
            state = "unknown" if str(data.get("state", "")) == "unknown" else "answered"
            resources = [
                str(item)
                for item in (data.get("resources") or [])
                if isinstance(item, (str, int))
            ]
            return Answer(text=text, cited=cited, state=state, resources=resources)
        except (json.JSONDecodeError, KeyError, TypeError):
            return Answer(text=content.strip(), cited=[])

    def generate_answer(
        self,
        question: str,
        passages: list[Passage],
        context: GenerationContext | None = None,
    ) -> Answer:
        if not self._client:
            return Answer(text="", cited=[])
        response = self._client.chat.completions.create(
            model=self.model,
            temperature=0.3,
            response_format={"type": "json_object"},
            messages=self._messages(question, passages, context),
        )
        content = response.choices[0].message.content or ""
        return self._parse_answer_json(content, len(passages))

    # -- summarizing -----------------------------------------------------

    def summarize(self, text: str) -> str | None:
        if not self._client or not text.strip():
            return None
        try:
            response = self._client.chat.completions.create(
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
            return Verdict(correct=False, feedback="Grading is unavailable right now.")
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                temperature=0.0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": GRADER_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Question: {question}\n"
                            f"Expected answer: {expected}\n"
                            f"Visitor's answer: {given}"
                        ),
                    },
                ],
            )
            data = json.loads(response.choices[0].message.content or "{}")
            return Verdict(
                correct=bool(data.get("correct")),
                feedback=str(data.get("feedback") or "").strip()
                or ("That's right." if data.get("correct") else "Not quite yet."),
                confidence=(
                    float(data["confidence"]) if "confidence" in data else None
                ),
            )
        except Exception:
            # Never let a grader outage hard-fail the unlock flow.
            return Verdict(
                correct=False,
                feedback="I couldn't grade that just now — please try again.",
            )
