"""Assemble extracted sections into a reviewable portfolio draft.

Two paths, same output shape:

  heuristic — always available, no network, no key. Derives questions from
              facts the extractors actually observed, so an expected answer
              is never invented.
  llm       — used when a provider is configured. Writes richer questions
              from the document text, and a better tagline and intro.

The heuristic path is not a degraded fallback: it is the default that makes a
fresh clone work, and the LLM path only replaces the parts it can improve.
"""

from __future__ import annotations

import re

from app.llm.base import LLMProvider
from app.portfolio.models import QuestionOption
from app.setup.extract import Section
from app.setup.models import (
    DraftDocument,
    DraftIdentity,
    DraftLevel,
    DraftQuestion,
    PortfolioDraft,
)

# The tier skeleton a draft is built on. Names are the wizard's suggestion —
# the owner renames them during review, and nothing keys off these strings.
# The professional portfolio is public; only the personal side is optional.
LEVEL_TEMPLATE = [
    {
        "key": "intro",
        "name": "The Surface",
        "subtitle": "Introduction",
        "description": "The short version: who this is and what they do.",
        "access": "public",
    },
    {
        "key": "work",
        "name": "The Work",
        "subtitle": "Experience",
        "description": "Roles held, systems built, and what was delivered.",
        "access": "public",
    },
    {
        "key": "craft",
        "name": "The Craft",
        "subtitle": "Technical depth",
        "description": "Projects, decisions, and the reasoning behind them.",
        "access": "public",
    },
    {
        "key": "backstage",
        "name": "Beyond work",
        "subtitle": "Explore more",
        "description": "Optional: the things that never fit on a CV.",
        "access": "challenge",
    },
]

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_NAME_LINE = re.compile(r"^[A-Z][A-Za-z'’.-]+(?: [A-Z][A-Za-z'’.-]+){1,3}$")


def _can_generate(provider: LLMProvider | None) -> bool:
    """Whether this provider can actually write text.

    The local processor reports `available` — it answers questions fine — but
    it has no generative model behind it. Asking it to write questions would
    always fail, and reporting that as an error would be misleading when the
    real situation is simply "no API key configured".
    """
    return provider is not None and getattr(provider, "_client", None) is not None


def _slug(text: str, fallback: str = "item") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (slug or fallback)[:48]


def guess_display_name(sections: list[Section]) -> str:
    """Pull a person's name off the top of a resume, if it looks like one.

    Checks the stashed header first: a resume's name line is usually too short
    to survive sectioning on its own, so `split_sections` keeps it aside.
    """
    if not sections:
        return ""

    candidates: list[str] = []
    header = sections[0].facts.get("header")
    if header:
        candidates += header.split("\n")[:6]
    for section in sections[:2]:
        candidates += section.content.split("\n")[:6]

    for line in candidates:
        candidate = line.strip()
        # A name line is short, title-cased, and has no email or digits.
        if (
            _NAME_LINE.match(candidate)
            and not _EMAIL.search(candidate)
            and not any(ch.isdigit() for ch in candidate)
        ):
            return candidate
    return ""


_URLISH = re.compile(r"https?://|www\.|\.(com|io|dev|org|net)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")


def guess_headline(sections: list[Section], name: str = "") -> str:
    """A professional one-liner, if the material states one plainly.

    Two places are tried, in order: a short line in the resume header after
    the name ("Senior Backend Engineer"), then the opening sentence of the
    summary when it is short enough to be a headline. Nothing is composed —
    if neither exists the headline stays blank for the owner to write.
    """
    if not sections:
        return ""

    for line in _header_lines(sections):
        if line == name:
            continue
        if 2 <= len(line.split()) <= 10 and not _is_contact_line(line):
            return line[:160]

    first = _SENTENCE_END.split(_summary_prose(sections, name), maxsplit=1)[0].strip()
    if 3 <= len(first.split()) and len(first) <= 120:
        return first.rstrip(".")
    return ""


def _is_heading(line: str) -> bool:
    return line.startswith("#") or (line.isupper() and len(line.split()) <= 4)


def _is_contact_line(line: str) -> bool:
    return bool(
        _EMAIL.search(line)
        or _URLISH.search(line)
        or any(ch.isdigit() for ch in line)
        or "·" in line
        or "|" in line
    )


def _header_lines(sections: list[Section]) -> list[str]:
    """The lines above the first heading — a resume's name/contact block."""
    header = sections[0].facts.get("header") or ""
    lines: list[str] = []
    for raw in header.split("\n")[:8]:
        line = raw.strip()
        if _is_heading(line):
            break
        if line:
            lines.append(line)
    return lines


def _summary_prose(sections: list[Section], name: str = "") -> str:
    """The intro's actual prose, without the name/contact header around it.

    The header usually shares the intro section with the summary, so it is
    stripped line by line here rather than trusting the section boundary.
    """
    skip = set(_header_lines(sections)) | {name}
    for section in sections:
        if section.bucket != "intro":
            continue
        kept = [
            line.strip()
            for line in section.content.split("\n")
            if line.strip()
            and line.strip() not in skip
            and not _is_heading(line.strip())
            # Only obvious contact details — a summary line with a number in
            # it ("six years", "3 teams") is still prose.
            and not _EMAIL.search(line)
            and not _URLISH.search(line)
        ]
        prose = " ".join(" ".join(kept).split())
        if len(prose.split()) >= 4:
            return prose
    return ""


# ------------------------------------------------------ heuristic questions ---


def _heuristic_questions(sections: list[Section]) -> list[DraftQuestion]:
    """Derive questions only from facts an extractor actually recorded.

    Nothing here guesses an expected answer from prose — a challenge whose
    answer is wrong is worse than no challenge at all.
    """
    questions: list[DraftQuestion] = []

    for section in sections:
        facts = section.facts

        # GitHub gives us a language distribution: a real multiple choice.
        top_language = facts.get("top_language")
        if top_language:
            others = [lang for lang in facts.get("languages", []) if lang != top_language]
            distractors = (others + ["Rust", "Go", "Ruby"])[:3]
            options = [QuestionOption(id="a", text=top_language)] + [
                QuestionOption(id=chr(ord("b") + i), text=name)
                for i, name in enumerate(distractors)
            ]
            questions.append(
                DraftQuestion(
                    key="gh-language",
                    level_key=section.bucket,
                    type="multiple_choice",
                    prompt="Which language shows up most across their public projects?",
                    expected="a",
                    options=options,
                    hint="Ask what they build things with.",
                )
            )

        repo_count = facts.get("repo_count")
        if repo_count:
            questions.append(
                DraftQuestion(
                    key="gh-count",
                    level_key=section.bucket,
                    type="number",
                    prompt="Roughly how many public projects are described here?",
                    expected=str(repo_count),
                    hint="Count the projects listed, not the technologies.",
                )
            )

        position_count = facts.get("position_count")
        if position_count:
            questions.append(
                DraftQuestion(
                    key="li-positions",
                    level_key="work",
                    type="number",
                    prompt="How many roles are listed in their work history?",
                    expected=str(position_count),
                    hint="Count job titles, not individual responsibilities.",
                )
            )

    # A resume's experience section has countable roles even without LinkedIn.
    if not any(q.key == "li-positions" for q in questions):
        work = next((s for s in sections if s.bucket == "work"), None)
        if work:
            roles = _count_roles(work.content)
            if roles >= 2:
                questions.append(
                    DraftQuestion(
                        key="cv-roles",
                        level_key="work",
                        type="number",
                        prompt="How many roles are described in their work history?",
                        expected=str(roles),
                        hint="Count job titles, not individual responsibilities.",
                    )
                )

    return questions


# A role line looks like "Senior Engineer, Northwind Pay, 2021 - present" or
# "Engineer at Tidewater (2019-2021)": a title, then a year range.
_ROLE_LINE = re.compile(r"(19|20)\d{2}\s*[-–—]\s*((19|20)\d{2}|present|current|now)", re.I)


def _count_roles(text: str) -> int:
    """Count date-ranged entries in an experience section.

    Only counts lines carrying an explicit year range, so prose that merely
    mentions a year is not miscounted as a job.
    """
    return sum(1 for line in text.split("\n") if _ROLE_LINE.search(line))


def _placeholder_question(level_key: str) -> DraftQuestion:
    """A blank prompt for an optional tier the heuristics couldn't cover.

    Shipped with `include=False` so nothing half-written reaches the live
    portfolio; it exists to give the owner a starting point in the editor.
    """
    return DraftQuestion(
        key=f"{level_key}-draft",
        level_key=level_key,
        type="short_text",
        prompt="",
        expected="",
        hint="",
        include=False,
    )


# ------------------------------------------------------------- assembly ---


def build_draft(
    sections: list[Section],
    *,
    owner_name: str = "",
    site_name: str = "",
    provider: LLMProvider | None = None,
    use_llm: bool = True,
) -> PortfolioDraft:
    """Turn classified sections into a complete, reviewable draft."""
    warnings: list[str] = []

    if not sections:
        return PortfolioDraft(
            warnings=["Nothing could be read from the sources you provided."]
        )

    used_buckets = {section.bucket for section in sections}
    name = owner_name.strip() or guess_display_name(sections)
    if not name:
        warnings.append(
            "Couldn't work out your name from the source — add it below or in "
            "Profile & theme."
        )

    # -- tiers: keep only those that received content ---------------------
    levels: list[DraftLevel] = [
        DraftLevel(
            key=template["key"],
            name=template["name"],
            subtitle=template["subtitle"],
            description=template["description"],
            order=order,
            access=template["access"],
        )
        for order, template in enumerate(LEVEL_TEMPLATE, start=1)
        if template["key"] in used_buckets
    ]
    # A visitor must always have something to read.
    if levels and not any(level.access == "public" for level in levels):
        levels[0].access = "public"

    # -- documents ---------------------------------------------------------
    documents: list[DraftDocument] = []
    seen_keys: set[str] = set()
    for index, section in enumerate(sections):
        key = _slug(section.title, f"section-{index}")
        while key in seen_keys:
            key = f"{key}-{index}"
        seen_keys.add(key)

        documents.append(
            DraftDocument(
                key=key,
                title=section.title,
                level_key=section.bucket,
                content=section.content,
                source=section.source,  # type: ignore[arg-type]
            )
        )

    # -- questions ---------------------------------------------------------
    # Only an optional tier asks questions, and a visitor has to be able to
    # answer them before opening it, so they are written from the public
    # tiers' material and then attached to the optional tier.
    public_keys = {level.key for level in levels if level.access == "public"}
    gate = next((level for level in levels if level.access == "challenge"), None)
    questions = [q for q in _heuristic_questions(sections) if q.level_key in public_keys]
    generated_by = "heuristic"

    if gate and use_llm and _can_generate(provider):
        llm_questions, llm_warning = _llm_questions(provider, documents, public_keys)
        if llm_questions:
            # Prefer generated questions, but keep heuristic ones whose answers
            # came from counted facts — those are more reliably correct.
            factual = [q for q in questions if q.type in {"number", "multiple_choice"}]
            questions = factual + llm_questions
            generated_by = "llm"
        if llm_warning:
            warnings.append(llm_warning)

    if gate is None:
        questions = []
    else:
        questions = [
            q.model_copy(update={"level_key": gate.key})
            for q in questions
            if q.level_key in public_keys
        ]
        if not any(q.include for q in questions):
            questions.append(_placeholder_question(gate.key))
            warnings.append(
                f"No questions were written for “{gate.name}”, so it stays closed "
                "until you add some in Access tiers."
            )

    # -- identity ----------------------------------------------------------
    identity = _build_identity(name, site_name, sections, provider, use_llm)

    return PortfolioDraft(
        identity=identity,
        levels=levels,
        documents=documents,
        questions=questions,
        generated_by=generated_by,  # type: ignore[arg-type]
        sources_used=sorted({s.source for s in sections}),  # type: ignore[arg-type]
        warnings=warnings,
    )


def _build_identity(
    name: str,
    site_name: str,
    sections: list[Section],
    provider: LLMProvider | None,
    use_llm: bool,
) -> DraftIdentity:
    """Draft the site name and owner profile. Only identity — never styling.

    The site name defaults to the owner's name, which is what most personal
    portfolios are called; with no name it stays blank, meaning "keep the
    current one" at apply time.
    """
    bio = _summary_prose(sections, name)[:600]

    if use_llm and _can_generate(provider):
        better = _llm_intro(provider, sections)
        if better:
            bio = better

    return DraftIdentity(
        site_name=(site_name.strip() or name)[:80],
        owner_name=name[:80],
        headline=guess_headline(sections, name),
        bio=bio[:1000],
    )


# ------------------------------------------------------------ LLM path ---

QUESTION_PROMPT = """You write challenge questions for an interactive portfolio.

Given documents grouped by level, write 2 questions per level that can only be
answered by someone who actually read that level's documents.

Rules:
- The answer MUST be stated in the document text. Never invent facts.
- Vary the types. Use "yes_no", "number", "multiple_choice", or "short_text".
- For "multiple_choice", give 3-4 options and set expected to the correct id.
- For "number", expected must be a bare numeral.
- For "yes_no", expected must be "yes" or "no".
- For "short_text", expected must be a few words, not a sentence.
- Write a hint that points at where to look WITHOUT giving the answer away.
- Skip a level entirely if its documents don't support a factual question.

Return JSON: {"questions": [{"level_key": "...", "type": "...", "prompt": "...",
"expected": "...", "options": [{"id": "a", "text": "..."}], "hint": "..."}]}"""

INTRO_PROMPT = """Write a 2-3 sentence introduction for this person's portfolio,
in the first person, from the source material below.

Be factual and grounded in the text. Do not invent achievements, employers,
titles, or numbers. Plain and specific, not salesy. Return only the paragraph."""


def _llm_questions(
    provider: LLMProvider, documents: list[DraftDocument], level_keys: set[str]
) -> tuple[list[DraftQuestion], str | None]:
    """Ask the provider for questions. Returns (questions, warning)."""
    import json

    grouped: dict[str, list[str]] = {}
    for document in documents:
        if document.level_key in level_keys:
            grouped.setdefault(document.level_key, []).append(
                f"### {document.title}\n{document.content[:2500]}"
            )

    context = "\n\n".join(
        f"## LEVEL: {key}\n" + "\n\n".join(chunks) for key, chunks in grouped.items()
    )[:24000]

    raw = _ask_json(provider, QUESTION_PROMPT, context)
    if raw is None:
        return [], "Couldn't generate questions with the model; used built-in rules instead."

    try:
        payload = json.loads(raw)
        items = payload.get("questions", [])
    except (json.JSONDecodeError, AttributeError):
        return [], "The model's question output wasn't readable; used built-in rules instead."

    questions: list[DraftQuestion] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        level_key = str(item.get("level_key", "")).strip()
        if level_key not in level_keys:
            continue
        try:
            questions.append(
                DraftQuestion(
                    key=f"ai-{level_key}-{index}",
                    level_key=level_key,
                    type=str(item.get("type", "short_text")),  # type: ignore[arg-type]
                    prompt=str(item.get("prompt", "")).strip()[:500],
                    expected=str(item.get("expected", "")).strip()[:1000],
                    options=[
                        QuestionOption(id=str(o["id"])[:16], text=str(o["text"])[:200])
                        for o in (item.get("options") or [])
                        if isinstance(o, dict) and o.get("id") and o.get("text")
                    ],
                    hint=(str(item.get("hint")).strip()[:300] or None)
                    if item.get("hint")
                    else None,
                )
            )
        except Exception:
            # One malformed question shouldn't lose the rest of the batch.
            continue

    valid = [q for q in questions if q.prompt and q.expected]
    return valid, None if valid else "The model returned no usable questions."


def _llm_intro(provider: LLMProvider, sections: list[Section]) -> str:
    material = "\n\n".join(
        f"## {s.title}\n{s.content[:1500]}" for s in sections[:5]
    )[:12000]
    text = _ask_text(provider, INTRO_PROMPT, material)
    return (text or "").strip()[:600]


# Longer than a visitor's answer may take: the owner asked for a whole draft.
OWNER_TIMEOUT_SECONDS = 120


def _ask_json(provider: LLMProvider, system: str, user: str) -> str | None:
    """Reach the provider's chat interface for a JSON reply, if it has one."""
    client = getattr(provider, "_client", None)
    if client is None:
        return None
    try:
        response = client.chat.completions.create(
            model=getattr(provider, "model", "gpt-4o-mini"),
            temperature=0.4,
            timeout=OWNER_TIMEOUT_SECONDS,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return response.choices[0].message.content
    except Exception:
        return None


def _ask_text(provider: LLMProvider, system: str, user: str) -> str | None:
    client = getattr(provider, "_client", None)
    if client is None:
        return None
    try:
        response = client.chat.completions.create(
            model=getattr(provider, "model", "gpt-4o-mini"),
            temperature=0.5,
            timeout=OWNER_TIMEOUT_SECONDS,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        )
        return response.choices[0].message.content
    except Exception:
        return None
