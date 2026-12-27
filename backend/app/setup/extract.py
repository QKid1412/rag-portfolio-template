"""Turn raw source material into classified sections.

Each extractor returns a list of `Section` — a title, its text, and which
bucket it belongs in. Bucket assignment is keyword-based and deliberately
boring: it is a first guess the owner then corrects on the review screen, not
an attempt at document understanding.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field

# The four buckets a section can land in. These map onto the default level
# structure; the owner can reassign anything during review.
BUCKETS = ("intro", "work", "craft", "backstage")

# Heading keywords per bucket, checked in order. First match wins, so more
# specific buckets must come before more general ones.
BUCKET_KEYWORDS: dict[str, tuple[str, ...]] = {
    "intro": (
        "summary", "about", "profile", "objective", "introduction", "bio",
        "contact", "personal statement", "who i am",
    ),
    "work": (
        "experience", "employment", "work history", "career", "positions",
        "professional", "roles", "internship",
    ),
    "craft": (
        "project", "skill", "technical", "technology", "stack", "publication",
        "portfolio", "open source", "certification", "education", "research",
        "qualification", "licence", "license", "exhibition", "case stud",
    ),
    "backstage": (
        "interest", "hobb", "volunteer", "award", "honor", "language",
        "activity", "reference", "philosophy", "misc",
    ),
}

# Lines that look like a heading in a plain-text resume.
_MD_HEADING = re.compile(r"^\s{0,3}(#{1,4})\s+(.+?)\s*#*\s*$")
_UNDERLINE = re.compile(r"^\s*[-=_]{3,}\s*$")

MIN_SECTION_WORDS = 12


@dataclass
class Section:
    """One classified chunk of source material."""

    title: str
    content: str
    bucket: str = "intro"
    source: str = "text"
    facts: dict = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.content.split())


def classify(title: str) -> str | None:
    """Map a heading to a bucket, or None when nothing matches."""
    lowered = title.lower()
    for bucket in BUCKETS:
        if any(keyword in lowered for keyword in BUCKET_KEYWORDS[bucket]):
            return bucket
    return None


def _looks_like_heading(line: str, next_line: str | None) -> str | None:
    """Return the heading text when this line reads as a section heading."""
    stripped = line.strip()
    if not stripped or len(stripped) > 80:
        return None

    markdown = _MD_HEADING.match(line)
    if markdown:
        return markdown.group(2).strip()

    # "EXPERIENCE" / "Work Experience" followed by an underline rule.
    if next_line is not None and _UNDERLINE.match(next_line):
        return stripped

    # A short ALL-CAPS line with no trailing punctuation.
    letters = [c for c in stripped if c.isalpha()]
    if letters and all(c.isupper() for c in letters) and not stripped.endswith((".", ",")):
        return stripped

    # A short Title Case line that matches a known section keyword.
    if len(stripped.split()) <= 4 and classify(stripped):
        return stripped

    return None


def split_sections(text: str, source: str = "text") -> list[Section]:
    """Split a resume or pasted document into classified sections.

    Falls back to a single section when no headings are detectable, rather
    than shredding prose into meaningless fragments.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")

    sections: list[Section] = []
    current_title = "Overview"
    current: list[str] = []

    for index, line in enumerate(lines):
        next_line = lines[index + 1] if index + 1 < len(lines) else None
        heading = _looks_like_heading(line, next_line)

        if heading and not _UNDERLINE.match(line):
            if current and " ".join(current).strip():
                sections.append(Section(current_title, "\n".join(current).strip(), source=source))
            current_title, current = heading, []
            continue

        if _UNDERLINE.match(line):
            continue
        current.append(line)

    if current and " ".join(current).strip():
        sections.append(Section(current_title, "\n".join(current).strip(), source=source))

    # Assign buckets. Unclassifiable sections default to intro when they come
    # first (a resume usually opens with a summary) and craft otherwise.
    for position, section in enumerate(sections):
        section.bucket = classify(section.title) or ("intro" if position == 0 else "craft")

    merged = _merge_thin_sections(sections)
    kept = [s for s in merged if s.word_count >= 4]

    # A resume's name/contact header is short enough to be dropped by the
    # filter above, but it carries the single most useful fact in the file.
    # Stash it so the generator can still read a name off it.
    header = merged[0].content if merged else text[:400]
    if kept:
        kept[0].facts.setdefault("header", header)
    return kept


def _merge_thin_sections(sections: list[Section]) -> list[Section]:
    """Fold very short sections into the previous one in the same bucket.

    Resumes often break a single idea across several tiny headings; indexing
    each as its own document produces useless retrieval units.
    """
    if not sections:
        return []

    merged: list[Section] = [sections[0]]
    for section in sections[1:]:
        previous = merged[-1]
        if section.word_count < MIN_SECTION_WORDS and section.bucket == previous.bucket:
            previous.content = f"{previous.content}\n\n## {section.title}\n{section.content}"
        else:
            merged.append(section)
    return merged


# ------------------------------------------------------------- GitHub -----


class GitHubError(RuntimeError):
    """Raised when public repository data could not be fetched."""


def fetch_github(username: str, limit: int = 12, timeout: int = 15) -> list[Section]:
    """Build sections from a user's public repositories.

    Uses the unauthenticated public API, which is rate-limited to 60 requests
    per hour per IP. Only public data is read, and nothing is sent besides the
    username the owner typed.
    """
    username = username.strip().lstrip("@")
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})", username):
        raise GitHubError(f"“{username}” is not a valid GitHub username.")

    url = (
        f"https://api.github.com/users/{username}/repos"
        f"?sort=updated&per_page={max(1, min(limit, 100))}"
    )
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/vnd.github+json", "User-Agent": "portfolio-setup"},
    )

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            repos = json.loads(response.read(5 * 1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise GitHubError(f"No public GitHub user called “{username}”.") from exc
        if exc.code in (403, 429):
            raise GitHubError(
                "GitHub is rate-limiting this IP (60 requests/hour without a "
                "token). Wait a few minutes and try again."
            ) from exc
        raise GitHubError(f"GitHub returned {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise GitHubError("Couldn't reach GitHub. Check your connection.") from exc
    except json.JSONDecodeError as exc:
        raise GitHubError("GitHub returned something unreadable.") from exc

    if not isinstance(repos, list):
        raise GitHubError("GitHub returned an unexpected response.")

    # Forks and empty repos say little about someone's work.
    owned = [
        repo
        for repo in repos
        if isinstance(repo, dict) and not repo.get("fork") and repo.get("description")
    ]
    if not owned:
        raise GitHubError(
            f"“{username}” has no public, non-forked repositories with descriptions."
        )

    languages: dict[str, int] = {}
    lines = [f"# Public projects on GitHub ({username})", ""]
    for repo in owned:
        name = str(repo.get("name", "")).strip()
        description = str(repo.get("description", "")).strip()
        language = (repo.get("language") or "").strip()
        stars = repo.get("stargazers_count") or 0
        topics = [t for t in (repo.get("topics") or []) if isinstance(t, str)]

        if language:
            languages[language] = languages.get(language, 0) + 1

        lines.append(f"## {name}")
        lines.append(description)
        details = []
        if language:
            details.append(f"Primary language: {language}")
        if stars:
            details.append(f"{stars} stars")
        if topics:
            details.append(f"Topics: {', '.join(topics[:6])}")
        if details:
            lines.append("")
            lines.append(" · ".join(details))
        lines.append("")

    top_language = max(languages, key=languages.get) if languages else ""
    return [
        Section(
            title="Public projects",
            content="\n".join(lines).strip(),
            bucket="craft",
            source="github",
            facts={
                "repo_count": len(owned),
                "top_language": top_language,
                "languages": sorted(languages, key=languages.get, reverse=True)[:6],
                "username": username,
            },
        )
    ]


# ----------------------------------------------------------- LinkedIn -----


# LinkedIn's export is a ZIP of CSVs. Only these are useful for a portfolio.
LINKEDIN_FILES = {
    "Profile.csv": "intro",
    "Positions.csv": "work",
    "Education.csv": "craft",
    "Projects.csv": "craft",
    "Skills.csv": "craft",
}


LINKEDIN_MAX_UNPACKED = 20 * 1024 * 1024


def _read_csv(raw: bytes) -> list[dict]:
    try:
        text = raw.decode("utf-8-sig", errors="replace")
    except Exception:
        return []
    return [row for row in csv.DictReader(io.StringIO(text)) if any(row.values())]


def _rows_to_markdown(title: str, rows: list[dict], limit: int = 40) -> str:
    """Render CSV rows as readable prose rather than a table.

    Retrieval works on sentences, so a markdown table of one-word cells embeds
    far worse than "Role at Company (dates): description".
    """
    lines = [f"# {title}", ""]
    for row in rows[:limit]:
        values = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        headline = (
            values.get("Title")
            or values.get("Name")
            or values.get("School Name")
            or values.get("First Name", "")
        )
        company = values.get("Company Name") or values.get("Degree Name") or ""
        started, finished = values.get("Started On", ""), values.get("Finished On", "")
        period = " – ".join([p for p in (started, finished) if p])
        description = values.get("Description") or values.get("Headline") or ""

        heading = " at ".join([p for p in (headline, company) if p]) or "Entry"
        lines.append(f"## {heading}")
        if period:
            lines.append(f"{period}")
        if description:
            lines.append("")
            lines.append(description)
        lines.append("")
    return "\n".join(lines).strip()


def extract_linkedin(archive: bytes) -> list[Section]:
    """Read a LinkedIn data export (the ZIP they email you)."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive))
    except zipfile.BadZipFile as exc:
        raise ValueError(
            "That doesn't look like a LinkedIn export. Upload the .zip "
            "LinkedIn emails you from Settings → Get a copy of your data."
        ) from exc

    # A small zip can unpack to gigabytes. Python never reads an entry past the
    # size it states, so checking the stated sizes is enough.
    by_name = {info.filename.split("/")[-1]: info for info in zf.infolist()}
    if sum(by_name[f].file_size for f in LINKEDIN_FILES if f in by_name) > LINKEDIN_MAX_UNPACKED:
        raise ValueError("That export unpacks to more than 20 MB, which isn't a LinkedIn export.")
    sections: list[Section] = []
    position_count = 0

    for filename, bucket in LINKEDIN_FILES.items():
        entry = by_name.get(filename)
        if not entry:
            continue
        try:
            rows = _read_csv(zf.read(entry))
        except (csv.Error, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise ValueError(f"{filename} in that export can't be read.") from exc
        if not rows:
            continue

        title = filename.replace(".csv", "")
        if filename == "Positions.csv":
            position_count = len(rows)
        sections.append(
            Section(
                title=title,
                content=_rows_to_markdown(title, rows),
                bucket=bucket,
                source="linkedin",
                facts={"row_count": len(rows)},
            )
        )

    if not sections:
        raise ValueError(
            "No usable files found in that export. Expected at least one of: "
            + ", ".join(LINKEDIN_FILES)
        )

    if position_count:
        sections[0].facts["position_count"] = position_count
    return sections
