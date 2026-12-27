import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}

# Markdown comments are notes to the writer (the question templates in
# content-templates/ use them for hints), never something to quote.
_MARKDOWN_COMMENT = re.compile("<!--.*?-->", re.DOTALL)


def extract_text(file_path: Path) -> str:
    suffix = file_path.suffix.lower()
    if suffix == ".md":
        text = file_path.read_text(encoding="utf-8", errors="ignore")
        return _MARKDOWN_COMMENT.sub("", text)
    if suffix == ".txt":
        return file_path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".pdf":
        reader = PdfReader(str(file_path))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)
    if suffix == ".docx":
        doc = DocxDocument(str(file_path))
        return "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    raise ValueError(f"Unsupported file type: {suffix}")


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# Separators tried in order of decreasing structural strength: paragraph break,
# line break, sentence end, clause, then word. Falling back to a hard character
# cut only when a single fragment has no boundary at all.
_SEPARATORS = ["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " "]


def _split_recursive(text: str, chunk_size: int, separators: list[str]) -> list[str]:
    """Split text into <= chunk_size pieces, preferring stronger separators."""
    if len(text) <= chunk_size:
        return [text] if text.strip() else []

    if not separators:
        # No boundary left; hard-cut on character count.
        return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]

    sep, *rest = separators
    if sep not in text:
        return _split_recursive(text, chunk_size, rest)

    pieces: list[str] = []
    for part in text.split(sep):
        segment = part + sep
        if len(segment) <= chunk_size:
            pieces.append(segment)
        else:
            pieces.extend(_split_recursive(segment, chunk_size, rest))
    return pieces


def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    """Split text on natural boundaries, then pack pieces into overlapping chunks.

    Unlike a blind character window, this keeps paragraphs and sentences intact
    so each chunk is a coherent unit for retrieval.
    """
    if not text:
        return []

    pieces = _split_recursive(text, chunk_size, _SEPARATORS)

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        if current and len(current) + len(piece) > chunk_size:
            chunks.append(current.strip())
            # Carry the tail of the previous chunk forward for context overlap.
            current = (current[-overlap:] if overlap else "") + piece
        else:
            current += piece

    if current.strip():
        chunks.append(current.strip())

    return [c for c in chunks if c]


_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


@dataclass(frozen=True)
class Chunk:
    """One retrievable unit, with the structure it came from.

    `text` is what is stored and quoted. `section` is the nearest heading
    above it and `title` the document's first top-level heading, both blank
    for text with no headings. They travel as chunk metadata, and are
    prepended to the text that gets *embedded* — a passage under "Developer
    Intern" is about the internship even when its sentences never say so.
    """

    text: str
    section: str = ""
    title: str = ""

    def embedding_text(self) -> str:
        label = " — ".join(part for part in (self.title, self.section) if part)
        if self.section and self.section == self.title:
            label = self.title
        return f"{label}\n{self.text}" if label else self.text


def _sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Split Markdown-style text into (heading, body) pairs, plus the title."""
    title = ""
    sections: list[tuple[str, str]] = []
    heading = ""
    body: list[str] = []

    def flush() -> None:
        content = "\n".join(body).strip()
        if content:
            sections.append((heading, content))

    for line in text.split("\n"):
        match = _HEADING.match(line.strip())
        if not match:
            body.append(line)
            continue
        flush()
        body = []
        heading = match.group(2).strip()
        if len(match.group(1)) == 1 and not title:
            title = heading
    flush()
    return title, sections


def chunk_sections(text: str, chunk_size: int, overlap: int) -> list[Chunk]:
    """Chunk along the document's own headings, then by size within a section.

    A section is the author's own unit of meaning, so it is kept whole when it
    fits, and never merged with its neighbours: a chunk that is half
    "Software Developer" and half "Developer Intern" embeds as neither.
    Text with no headings falls back to plain size-based chunking.
    """
    title, sections = _sections(text)
    if not sections:
        return []
    if len(sections) == 1 and not sections[0][0]:
        return [Chunk(text=c) for c in chunk_text(sections[0][1], chunk_size, overlap)]

    # Sections are not split further into paragraphs. That was measured on
    # the evaluation corpus and made retrieval worse (49 -> 45 cases): short
    # fragments lose the surrounding context that disambiguates them.
    chunks: list[Chunk] = []
    for heading, body in sections:
        for piece in chunk_text(body, chunk_size, overlap):
            chunks.append(Chunk(text=piece, section=heading, title=title))
    return chunks


def new_document_id() -> str:
    return str(uuid.uuid4())


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
