"""External resources the conversation is allowed to offer.

Every resource is derived from the owner's configured footer contacts, which
stay the single source of truth for how to reach them (§20). An answer can
also offer the links written in the passages it cites (`passage_links`).
Nothing here invents a URL, and no URL reaches the visitor that the owner did
not type into the console or a document — the language model only ever names a
resource *id*, which is resolved against this list on the server.

Which question a resource suits is configuration too: a contact carries
`topics`, and an owner who leaves that blank gets a sensible default inferred
from the icon slug they already chose.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.portfolio.models import ContactLink, PortfolioConfig

# What a resource can be good for. Small on purpose: these are the shapes of
# question a portfolio actually gets, not a taxonomy.
TOPICS = ("career", "code", "projects", "contact")

# Question wording -> topic. Matched as whole words against the question, so
# "worked" doesn't fire on "network".
TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "career": (
        "experience", "career", "employment", "job", "jobs", "role", "roles",
        "resume", "cv", "background", "company", "companies", "employer",
        "worked", "work history", "position", "positions", "hired", "tenure",
        "profile", "linkedin",
    ),
    "code": (
        "code", "codebase", "repo", "repos", "repository", "source",
        "implementation", "implement", "github", "open source", "commit",
        "library", "package", "snippet", "pull request",
    ),
    "projects": (
        "project", "projects", "portfolio", "built", "build", "case study",
        "demo", "website", "site", "blog", "article", "writing", "wrote",
        "side project", "showcase",
    ),
    "contact": (
        "contact", "reach", "email", "e-mail", "touch", "hire", "hiring",
        "available", "availability", "message", "connect", "talk", "call",
        "chat with you", "work together", "collaborate", "freelance",
    ),
}

# The same in Chinese, matched anywhere in the question: Chinese has no spaces
# to mark where a word ends.
TOPIC_KEYWORDS_ZH: dict[str, tuple[str, ...]] = {
    "career": ("简历", "履历", "工作经历", "工作经验", "职业经历", "领英", "哪家公司", "哪些公司"),
    "code": ("代码", "源码", "开源", "代码仓库"),
    "projects": ("项目", "作品", "博客", "网站"),
    "contact": ("联系你", "联系方式", "怎么联系", "邮箱", "你合作", "合作机会", "找到你", "加你微信"),
}

# Questions better settled with the owner than with a website: pay, visas,
# start dates, whether they'd take a job. They count as contact questions, so
# the reply comes with a way to ask.
DIRECT_KEYWORDS: tuple[str, ...] = (
    "opportunity", "opportunities", "job offer", "open to work", "salary",
    "compensation", "pay expectations", "visa", "sponsorship", "work permit",
    "notice period", "start date", "relocate", "relocation", "consulting",
    "contract work", "part time", "freelance", "resume", "cv",
)
DIRECT_KEYWORDS_ZH: tuple[str, ...] = (
    "新机会", "工作机会", "换工作", "跳槽", "求职", "薪资", "薪水", "工资", "薪酬",
    "签证", "工签", "到岗", "入职", "兼职", "外包", "自由职业", "接私活", "简历",
)

# The sensitive ones: pay, notice, hiring terms, a CV. These always get the
# fixed "ask me directly" reply, before any document or model is consulted, so
# no figure or phone number from an old CV is ever quoted. Whole phrases,
# because the reply replaces an answer: "what's on your resume" still belongs
# to the documents.
_SENSITIVE = re.compile(
    r"\b(salary|salaries|compensation|pay expectations?|notice period|"
    r"how much (do|did|would) you (earn|make|get paid|charge)|"
    r"(when|how soon) (can|could|would) you (be able to )?start|"
    r"(can|could|may|how do|how can) (i|we) hire you|(like|want|love) to hire you)\b"
    r"|\b((can|could|may) (i|we|you)|do you have (a|an|your|any)|send|share|download|copy of)\b"
    r".{0,25}\b(resume|cv)\b"
)
_SENSITIVE_ZH = re.compile(
    r"薪资|薪酬|年薪|(你|多少|期望).{0,8}(工资|薪水)|(工资|薪水).{0,4}多少|到岗|入职时间|"
    r"(看|要|发|给|有|下载).{0,6}简历"
)

# Looking for work, in more shapes than the keywords above catch. The owner's
# documents answer these ("Yes, I'm open to new opportunities"); matching one
# only adds the ways to get in touch.
_JOB = re.compile(
    r"\b(open to|open for|looking for|seeking|interested in|considering|available for|"
    r"exploring|searching for)\b.{0,25}\b(opportunit(y|ies)|jobs?|roles?|positions?|offers?|"
    r"employment)\b"
    r"|\b(open for|looking for|seeking|searching for) (new |contract |some )?work\b"
    r"|\b(authori[sz]ed|eligible|allowed) to work\b"
)
_JOB_ZH = re.compile(r"新的(工作)?机会|看机会|找(新)?工作")

# Fallback topics for a contact whose owner never set any, keyed on the icon
# slug they picked. Unknown slugs are treated as a way to reach the owner,
# which is the safe reading of "I put a link in my footer".
DEFAULT_TOPICS: dict[str, tuple[str, ...]] = {
    "linkedin": ("career", "contact"),
    "github": ("code", "projects"),
    "website": ("projects",),
    "site": ("projects",),
    "blog": ("projects",),
    "email": ("contact",),
    "mail": ("contact",),
}


@dataclass(frozen=True)
class Resource:
    """One offerable resource, resolved from a configured contact."""

    id: str
    label: str
    # The structured action a client should render. Deliberately two kinds.
    type: str  # external_link | contact
    icon: str
    url: str
    topics: tuple[str, ...]

    def offer_line(self) -> str:
        """How this resource is described to a language model."""
        return f"{self.id}: {self.label} — good for questions about {', '.join(self.topics)}"


def _topics_for(contact: ContactLink) -> tuple[str, ...]:
    explicit = tuple(t for t in contact.topics if t in TOPICS)
    if explicit:
        return explicit

    slug = (contact.icon or contact.label or contact.kind).strip().lower()
    if slug in DEFAULT_TOPICS:
        return DEFAULT_TOPICS[slug]
    return ("contact",) if contact.kind == "email" else ("contact",)


def available_resources(config: PortfolioConfig) -> list[Resource]:
    """Every resource the owner has enabled, in their configured order."""
    return [
        Resource(
            id=contact.id,
            label=contact.label,
            type="contact" if contact.kind == "email" else "external_link",
            icon=contact.icon or contact.kind,
            url=contact.href,
            topics=_topics_for(contact),
        )
        for contact in config.footer.visible_contacts()
    ]


def _plain(question: str) -> str:
    """Lowercase words only. "résumé" is asked both ways, so accents go too."""
    plain = "".join(
        c for c in unicodedata.normalize("NFKD", question) if not unicodedata.combining(c)
    )
    return " ".join(re.sub("[^a-z0-9 ]+", " ", plain.lower()).split())


def _mentions(question: str, words: tuple[str, ...], words_zh: tuple[str, ...]) -> bool:
    text = _plain(question)
    return any(f" {word} " in f" {text} " for word in words) or any(
        word in question for word in words_zh
    )


def _matched_topics(question: str) -> set[str]:
    topics = {
        topic
        for topic, keywords in TOPIC_KEYWORDS.items()
        if _mentions(question, keywords, TOPIC_KEYWORDS_ZH[topic])
    }
    if is_direct_question(question):
        topics.add("contact")
    return topics


def is_direct_question(question: str) -> bool:
    """Whether this is one to take up with the owner: pay, visas, a new job."""
    return (
        is_sensitive_question(question)
        or bool(_JOB.search(_plain(question)) or _JOB_ZH.search(question))
        or _mentions(question, DIRECT_KEYWORDS, DIRECT_KEYWORDS_ZH)
    )


def is_sensitive_question(question: str) -> bool:
    """Whether this plainly asks about pay, notice, hiring terms or a CV."""
    return bool(_SENSITIVE.search(_plain(question)) or _SENSITIVE_ZH.search(question))


def ways_to_reach(config: PortfolioConfig, limit: int = 2) -> list[Resource]:
    """The owner's contact options, email first."""
    ways = [r for r in available_resources(config) if "contact" in r.topics]
    return sorted(ways, key=lambda r: r.type != "contact")[:limit]


def is_contact_question(question: str) -> bool:
    """Whether the visitor is asking how to get in touch.

    "How do I reach you" is not a gap in the portfolio when the owner has
    configured contact options — it is answered by them. Callers use this to
    lead with the offer instead of apologising for missing knowledge.
    """
    return "contact" in _matched_topics(question)


def named_resources(config: PortfolioConfig, question: str) -> list[Resource]:
    """Configured resources the question names outright ("your GitHub").

    Matched on whole words of the owner's own label or icon slug, so a
    platform is recognised because the owner configured it — not because it
    is on a list here.
    """
    words = set(re.sub(r"[^a-z0-9 ]+", " ", question.lower()).split())
    return [
        resource
        for resource in available_resources(config)
        if {resource.label.lower(), resource.icon.lower()} & words
    ]


def suggest(
    config: PortfolioConfig, question: str, limit: int = 2
) -> list[Resource]:
    """Resources worth offering alongside an answer to `question`.

    Returns nothing when the question doesn't obviously call for one — a link
    dropped under every answer stops reading as a suggestion and starts
    reading as furniture.
    """
    topics = _matched_topics(question)
    if not topics:
        return []

    resources = available_resources(config)
    ranked = [
        resource
        for resource in resources
        if topics.intersection(resource.topics)
    ]
    # A direct "how do I contact you" should lead with the contact options.
    if "contact" in topics:
        ranked.sort(key=lambda r: 0 if "contact" in r.topics else 1)
    if is_direct_question(question):
        # Someone weighing up working together wants the work as well.
        reach = ways_to_reach(config, limit)
        work = [r for r in resources if r not in reach and "projects" in r.topics]
        return reach + work[:2]
    return ranked[:limit]


def resolve(config: PortfolioConfig, ids: list[str], limit: int = 2) -> list[Resource]:
    """Turn model-supplied resource ids into configured resources.

    Anything that isn't a currently-enabled contact id is dropped, which is
    what stops a generated URL — or a hallucinated id — from ever reaching a
    visitor as a clickable action.
    """
    by_id = {resource.id: resource for resource in available_resources(config)}
    seen: set[str] = set()
    out: list[Resource] = []
    for raw in ids:
        resource = by_id.get(str(raw).strip())
        if resource and resource.id not in seen:
            seen.add(resource.id)
            out.append(resource)
        if len(out) >= limit:
            break
    return out


# -- links written in documents -------------------------------------------

# [Night Garden](https://example.com)
_MARKDOWN_LINK = re.compile(r"\[([^\[\]]+)\]\((https?://[^ )]+)\)")
_BARE_LINK = re.compile(r"""https?://[^\[\]\s<>()"'，。；、（）]+""")

_LINK_ICONS = {"github.com": "github", "linkedin.com": "linkedin"}


def without_link_markup(text: str) -> str:
    """`[Night Garden](https://…)` as just "Night Garden"; its link is a button."""
    return _MARKDOWN_LINK.sub(lambda match: match.group(1), text)


def same_url(url: str) -> str:
    """A form in which two spellings of the same address compare equal."""
    parts = urlsplit(url)
    host = parts.netloc.lower().removeprefix("www.")
    query = f"?{parts.query}" if parts.query else ""
    return f"{host}{parts.path.rstrip('/')}{query}"


def passage_links(texts: list[str], limit: int = 3) -> list[Resource]:
    """The web links written in these passages, as resources to offer.

    Callers pass only passages the answer cites, which the visitor may read.
    `[label](url)` gives the button its label; a bare address is its own.
    """
    found: list[tuple[str, str]] = []
    for text in texts:
        links = [(m.start(), m.group(1).strip(), m.group(2)) for m in _MARKDOWN_LINK.finditer(text)]
        # Blank out the labelled ones so their address isn't found twice.
        rest = _MARKDOWN_LINK.sub(lambda m: " " * len(m.group(0)), text)
        for match in _BARE_LINK.finditer(rest):
            url = match.group(0).rstrip(".,;:!?")
            links.append((match.start(), "", url))
        found += [(label, url) for _, label, url in sorted(links)]

    out: list[Resource] = []
    seen: set[str] = set()
    for label, url in found:
        key = same_url(url)
        if not urlsplit(url).netloc or key in seen:
            continue
        seen.add(key)
        host = key.split("/")[0]
        out.append(
            Resource(
                id=key,
                label=(label or key)[:60],
                type="external_link",
                icon=_LINK_ICONS.get(host, "globe"),
                url=url,
                topics=(),
            )
        )
        if len(out) >= limit:
            break
    return out
