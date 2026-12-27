"""What visitors actually asked.

This exists for one reason: the questions a portfolio *cannot* answer are the
most useful thing its owner can see. A question nobody could answer is a
missing document, a mis-assigned level, or a challenge that never fires — and
without this log the owner never finds out.

Storage is a JSON Lines file, appended to and trimmed: a low-volume,
owner-only, append-mostly log. With a database configured it is a table
instead (`app.db.sql_questions`), so it survives hosts that wipe the disk.

What is *not* stored is as much the point as what is. No IP address, no user
agent, no name, no answer text, no cookies. A visitor is a random id their own
browser generated, kept only as a salted hash, so two questions can be seen as
one conversation without the visitor becoming a profile.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.config import settings

LOG_FILE = "visitor_questions.jsonl"

# Keeping every question forever turns a feedback loop into an archive. This
# is generous for a portfolio and bounded for the filesystem.
MAX_RECORDS = 5000

# Conversational states, as recorded. `answered` is the only one that means
# the portfolio did its job.
STATES = ("answered", "unknown", "locked", "empty", "error")

# One process serves the site, but several threads: appending to the file must
# not land in the middle of rewriting it.
_FILE_LOCK = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def anonymous_id(raw: str | None) -> str:
    """A stable, non-reversible handle for one browser.

    Salted with the same secret that signs progress tokens, so the log cannot
    be correlated back to a visitor id even by someone holding the file.
    """
    if not raw:
        return ""
    from app.portfolio.progress import _load_secret

    digest = hashlib.sha256(f"{_load_secret()}|visitor|{raw}".encode("utf-8"))
    return digest.hexdigest()[:12]


@dataclass
class QuestionRecord:
    """One asked question, as stored."""

    id: str
    asked_at: str
    question: str
    visitor: str = ""
    state: str = "answered"
    answered: bool = True
    provider: str = ""
    level_ids: list[str] = field(default_factory=list)
    document_ids: list[str] = field(default_factory=list)
    # portfolio | knowledge — what the visitor could search at the time.
    mode: str = ""
    # How the reply was decided: strong | weak | none | locked | profile |
    # contact | banter (a joke back) | facts (the owner's own notes). "weak" on an unanswered question is the most useful signal an
    # owner gets: the portfolio has *nearby* material but nothing that
    # actually answers, i.e. a document worth extending.
    evidence: str = ""
    # The to-answer list: "" = not on it, "open" = someone would like an
    # answer, "done" = the owner has dealt with it.
    wanted: str = ""

    @classmethod
    def from_dict(cls, data: dict) -> "QuestionRecord | None":
        try:
            return cls(
                id=str(data["id"]),
                asked_at=str(data["asked_at"]),
                question=str(data["question"]),
                visitor=str(data.get("visitor", "")),
                state=str(data.get("state", "answered")),
                answered=bool(data.get("answered", True)),
                provider=str(data.get("provider", "")),
                level_ids=[str(x) for x in data.get("level_ids", [])],
                document_ids=[str(x) for x in data.get("document_ids", [])],
                mode=str(data.get("mode", "")),
                evidence=str(data.get("evidence", "")),
                wanted=str(data.get("wanted", "")),
            )
        except (KeyError, TypeError, ValueError):
            return None

    @property
    def asked_datetime(self) -> datetime:
        try:
            return datetime.fromisoformat(self.asked_at)
        except ValueError:
            return _now()


def normalize(question: str) -> str:
    """Fold a question for counting repeats: case, punctuation, whitespace."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", question.lower())).strip()


class QuestionLog:
    """Append-only log of visitor questions, read whole by the admin console."""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = directory or settings.portfolio_dir
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / LOG_FILE
        # Lines written, counted lazily once and then kept in step with
        # appends, so deciding whether to trim does not mean re-reading the
        # whole log on every question.
        self._count: int | None = None

    # -- writing ---------------------------------------------------------

    def record(
        self,
        question: str,
        *,
        state: str,
        visitor_id: str | None = None,
        provider: str = "",
        level_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        mode: str = "",
        evidence: str = "",
    ) -> QuestionRecord:
        record = QuestionRecord(
            id=uuid.uuid4().hex[:12],
            asked_at=_now().isoformat(timespec="seconds"),
            question=question.strip()[:2000],
            visitor=anonymous_id(visitor_id),
            state=state if state in STATES else "answered",
            answered=state == "answered",
            provider=provider,
            level_ids=sorted(set(level_ids or [])),
            document_ids=sorted(set(document_ids or [])),
            mode=mode,
            evidence=evidence,
        )

        self._append(record)
        return record

    def _append(self, record: QuestionRecord) -> None:
        with _FILE_LOCK:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")

            if self._count is None:
                self._count = len(self._lines())
            else:
                self._count += 1
            self._trim()

    def want(self, question_id: str) -> bool:
        """A visitor would like this one answered. False if they can't ask.

        Only a question that got no answer can go on the list, and one the
        owner already ticked off stays ticked off.
        """
        return self._change_wanted(question_id, "open", by_visitor=True)

    def set_wanted(self, question_id: str, wanted: str) -> bool:
        """The owner's side: add to the list, tick off, or take off."""
        return self._change_wanted(question_id, wanted, by_visitor=False)

    def _change_wanted(self, question_id: str, wanted: str, *, by_visitor: bool) -> bool:
        with _FILE_LOCK:
            lines = self._lines()
            for index, line in enumerate(lines):
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(data, dict) or data.get("id") != question_id:
                    continue
                if by_visitor:
                    if data.get("state") != "unknown":
                        return False
                    if data.get("wanted"):
                        return True
                data["wanted"] = wanted
                lines[index] = json.dumps(data, ensure_ascii=False)
                self._write_lines(lines)
                return True
        return False

    def _write_lines(self, lines: list[str]) -> None:
        """Replace the file in one step, so a crash can't leave half of it."""
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def _trim(self) -> None:
        """Drop the oldest records once the log outgrows its cap.

        Rewriting only when comfortably over the cap keeps this off the hot
        path for all but one request in a few hundred — and with the count
        kept in memory, the other requests don't read the file at all.
        """
        if (self._count or 0) <= MAX_RECORDS * 1.2:
            return
        lines = self._lines()
        self._write_lines(lines[-MAX_RECORDS:])
        self._count = min(len(lines), MAX_RECORDS)

    def delete(self, ids: list[str]) -> int:
        """Erase these questions for good. Returns how many there were."""
        gone = set(ids)
        with _FILE_LOCK:
            lines = self._lines()
            kept = []
            for line in lines:
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    data = None
                if not isinstance(data, dict) or data.get("id") not in gone:
                    kept.append(line)
            if len(kept) < len(lines):
                self._write_lines(kept)
                self._count = len(kept)
        return len(lines) - len(kept)

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)
        self._count = 0

    # -- reading ---------------------------------------------------------

    def _lines(self) -> list[str]:
        if not self.path.exists():
            return []
        try:
            return [
                line
                for line in self.path.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        except OSError:
            return []

    def all(self) -> list[QuestionRecord]:
        """Every record, newest first. A corrupt line is skipped, not fatal."""
        records: list[QuestionRecord] = []
        for line in self._lines():
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            record = QuestionRecord.from_dict(data)
            if record:
                records.append(record)
        records.reverse()
        return records

    def search(
        self,
        text: str = "",
        status: str = "all",
        days: int | None = None,
        limit: int = 200,
    ) -> list[QuestionRecord]:
        """Filter the log the way the console's controls do."""
        needle = text.strip().lower()
        cutoff = _now() - timedelta(days=days) if days else None

        results = []
        for record in self.all():
            if needle and needle not in record.question.lower():
                continue
            if status == "answered" and not record.answered:
                continue
            if status == "unanswered" and record.answered:
                continue
            if status in STATES and record.state != status:
                continue
            if status == "to_answer" and record.wanted != "open":
                continue
            if cutoff and record.asked_datetime < cutoff:
                continue
            results.append(record)
            if len(results) >= limit:
                break
        return results

    def stats(self, top: int = 5) -> dict:
        """The handful of numbers worth putting above the table."""
        records = self.all()
        now = _now()
        day_ago = now - timedelta(days=1)
        week_ago = now - timedelta(days=7)

        counts: dict[str, tuple[str, int]] = {}
        for record in records:
            key = normalize(record.question)
            if not key:
                continue
            _, count = counts.get(key, (record.question, 0))
            counts[key] = (record.question, count + 1)

        repeated = sorted(
            (
                {"question": question, "count": count}
                for question, count in counts.values()
                if count > 1
            ),
            key=lambda item: -item["count"],
        )[:top]

        return {
            "total": len(records),
            "today": sum(1 for r in records if r.asked_datetime >= day_ago),
            "this_week": sum(1 for r in records if r.asked_datetime >= week_ago),
            "answered": sum(1 for r in records if r.answered),
            "unanswered": sum(1 for r in records if not r.answered),
            "locked": sum(1 for r in records if r.state == "locked"),
            "to_answer": sum(1 for r in records if r.wanted == "open"),
            "most_asked": repeated,
        }


def make_log() -> QuestionLog:
    from app.db import get_database

    if get_database() is not None:
        from app.db.sql_questions import SqlQuestionLog

        return SqlQuestionLog()
    return QuestionLog()


_log: QuestionLog | None = None


def get_log() -> QuestionLog:
    global _log
    if _log is None:
        _log = make_log()
    return _log
