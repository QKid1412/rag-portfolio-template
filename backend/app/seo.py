"""What search engines, link previews and AI crawlers are given.

None of them signs in, answers a tier's questions or holds an invitation, so
everything here is built from `public_profile` alone: the owner's profile, the
home page's own text, public tiers and the contact links the footer shows.
Challenge and invitation tiers, documents and email addresses are never read,
so they cannot reach robots.txt, the sitemap, llms.txt, the structured data or
the page's HTML.

The site's address comes from `settings.public_url`. A deployed site that has
none gets no canonical link, sitemap or structured data rather than ones that
name the wrong address.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field

from starlette.requests import Request

from app.config import settings
from app.portfolio.models import PortfolioConfig
from app.portfolio.wording import localized

HEADINGS = {
    "en": {"questions": "Questions to start with", "links": "Links", "ask": "Ask a question"},
    "zh": {"questions": "可以先问这些", "links": "链接", "ask": "提问"},
}
NEEDS_SCRIPT = {
    "en": "This portfolio needs JavaScript to answer questions.",
    "zh": "需要启用 JavaScript 才能提问。",
}


@dataclass(frozen=True)
class PublicProfile:
    """What anyone may read without opening anything."""

    site_name: str
    tagline: str = ""
    intro: str = ""
    name: str = ""
    headline: str = ""
    bio: str = ""
    intro_title: str = ""
    intro_lines: list[tuple[str, str]] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    tiers: list[tuple[str, str]] = field(default_factory=list)
    links: list[tuple[str, str]] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.name or self.site_name

    @property
    def summary(self) -> str:
        return self.headline or self.tagline


def public_profile(config: PortfolioConfig, lang: str = "en") -> PublicProfile:
    def text(value: str) -> str:
        return " ".join(localized(value or "", lang).split())

    tiers = [level for level in config.ordered_levels() if level.access == "public"]
    questions = [*config.branding.suggested_questions]
    for tier in tiers:
        questions.extend(tier.suggested_questions)
    quick = config.settings.quick_intro
    shown = quick.show and bool(quick.items)
    footer = config.footer
    return PublicProfile(
        site_name=text(config.branding.site_name),
        tagline=text(config.branding.tagline),
        intro=text(config.branding.intro),
        name=text(config.owner.name),
        headline=text(config.owner.headline),
        bio=text(config.owner.bio),
        intro_title=text(quick.title) if shown else "",
        intro_lines=[(text(item.label), text(item.text)) for item in quick.items] if shown else [],
        questions=list(dict.fromkeys(filter(None, map(text, questions)))),
        tiers=[(text(tier.name), text(tier.description)) for tier in tiers],
        links=[
            (text(contact.label), contact.value.strip())
            for contact in footer.visible_contacts()
            if footer.show and contact.kind == "url"
        ],
    )


def public_address(request: Request) -> str:
    """The site's own address, without a trailing slash; "" when a deployed
    site hasn't been told it. On a laptop, the address being asked."""
    if settings.public_url or settings.is_public:
        return settings.public_url
    return str(request.base_url).rstrip("/")


def robots_txt(address: str) -> str:
    lines = [
        "# Every crawler is welcome, AI search and AI training included.",
        "User-agent: *",
        "Allow: /",
        "Disallow: /api/",
        "Disallow: /admin",
        "# The pictures link previews show.",
        "Allow: /api/v1/profile/",
    ]
    if address:
        lines += ["", f"Sitemap: {address}/sitemap.xml"]
    return "\n".join(lines) + "\n"


def sitemap_xml(address: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url><loc>{html.escape(address)}/</loc></url>\n"
        "</urlset>\n"
    )


def llms_txt(profile: PublicProfile, address: str, lang: str = "en") -> str:
    headings = HEADINGS[lang]
    parts = [f"# {profile.title}"]
    if profile.summary:
        parts.append(f"> {profile.summary}")
    parts += [line for line in (profile.bio, profile.tagline if profile.headline else "", profile.intro) if line]
    if profile.intro_lines:
        parts.append(f"## {profile.intro_title or profile.title}")
        parts.append("\n".join(f"- {_labelled(label, line)}" for label, line in profile.intro_lines))
    for name, description in profile.tiers:
        if description:
            parts.append(f"## {name}")
            parts.append(description)
    if profile.questions:
        parts.append(f"## {headings['questions']}")
        parts.append("\n".join(f"- {question}" for question in profile.questions))
    links = [(headings["ask"], f"{address}/")] if address else []
    links += profile.links
    if links:
        parts.append(f"## {headings['links']}")
        parts.append("\n".join(f"- [{_plain(label)}]({url})" for label, url in links))
    return "\n\n".join(parts) + "\n"


def _labelled(label: str, line: str) -> str:
    return f"{label}: {line}" if label else line


def _plain(label: str) -> str:
    return label.replace("[", "(").replace("]", ")")


def address_tags(address: str) -> str:
    if not address:
        return ""
    url = html.escape(f"{address}/", quote=True)
    return f'<link rel="canonical" href="{url}" />\n  <meta property="og:url" content="{url}" />'


def structured_data(profile: PublicProfile, address: str, lang: str, image: str = "") -> str:
    """JSON-LD for the home page: the site, and the owner when they are named."""
    if not address:
        return ""
    home = f"{address}/"
    site = {
        "@type": "WebSite",
        "@id": f"{home}#website",
        "url": home,
        "name": profile.site_name,
        "description": profile.tagline,
        "inLanguage": lang,
    }
    graph = [site]
    if profile.name:
        person = {
            "@type": "Person",
            "@id": f"{home}#person",
            "name": profile.name,
            "description": profile.headline,
            "url": home,
            "image": image,
            "sameAs": [url for _, url in profile.links],
        }
        page = {
            "@type": "ProfilePage",
            "@id": f"{home}#profile",
            "url": home,
            "name": profile.title,
            "description": profile.bio or profile.summary,
            "inLanguage": lang,
            "isPartOf": {"@id": site["@id"]},
            "mainEntity": {"@id": person["@id"]},
        }
        graph += [page, person]
    data = {
        "@context": "https://schema.org",
        "@graph": [{key: value for key, value in node.items() if value} for node in graph],
    }
    body = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return f'<script type="application/ld+json">{body}</script>'


def summary_html(profile: PublicProfile, lang: str = "en") -> str:
    """The public profile as plain HTML, for readers that run no scripts."""
    headings = HEADINGS[lang]
    esc = html.escape

    def items(lines: list[str]) -> str:
        return "<ul>" + "".join(f"<li>{line}</li>" for line in lines) + "</ul>"

    parts = [f"<h1>{esc(profile.title)}</h1>"]
    seen = {profile.title}
    for line in (profile.headline, profile.bio, profile.tagline, profile.intro):
        if line and line not in seen:
            seen.add(line)
            parts.append(f"<p>{esc(line)}</p>")
    if profile.intro_lines:
        parts.append(f"<h2>{esc(profile.intro_title or profile.title)}</h2>")
        parts.append(items([esc(_labelled(label, line)) for label, line in profile.intro_lines]))
    for name, description in profile.tiers:
        if description:
            parts.append(f"<h2>{esc(name)}</h2><p>{esc(description)}</p>")
    if profile.questions:
        parts.append(f"<h2>{esc(headings['questions'])}</h2>")
        parts.append(items([esc(question) for question in profile.questions]))
    if profile.links:
        parts.append(f"<h2>{esc(headings['links'])}</h2>")
        parts.append(items([
            f'<a href="{esc(url, quote=True)}" rel="noopener">{esc(label)}</a>'
            for label, url in profile.links
        ]))
    parts.append(f"<p>{esc(NEEDS_SCRIPT[lang])}</p>")
    return '<div class="boot-error">' + "".join(parts) + "</div>"
