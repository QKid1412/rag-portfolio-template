"""The visitor-question log in `visitor_questions`, capped like the file."""

from __future__ import annotations

from app.db import require
from app.db.connection import Cursor, dumps, loads
from app.services.questions import MAX_RECORDS, QuestionLog, QuestionRecord


def insert_question(cursor: Cursor, record: QuestionRecord) -> None:
    cursor.execute(
        "INSERT INTO visitor_questions (id, asked_at, question, visitor, state, answered,"
        " provider, tier_ids, document_ids, mode, evidence, wanted)"
        " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)"
        " ON CONFLICT (id) DO NOTHING",
        (
            record.id, record.asked_at, record.question, record.visitor, record.state,
            record.answered, record.provider, dumps(record.level_ids),
            dumps(record.document_ids), record.mode, record.evidence, record.wanted,
        ),
    )


class SqlQuestionLog(QuestionLog):
    def __init__(self) -> None:  # noqa: D107 - nothing to load
        pass

    def _append(self, record: QuestionRecord) -> None:
        with require().transaction() as cursor:
            insert_question(cursor, record)
            cutoff = cursor.execute(
                "SELECT asked_at FROM visitor_questions ORDER BY asked_at DESC, id DESC"
                " LIMIT 1 OFFSET %s",
                (MAX_RECORDS,),
            ).fetchone()
            if cutoff:
                cursor.execute(
                    "DELETE FROM visitor_questions WHERE asked_at < %s", (cutoff["asked_at"],)
                )

    def _change_wanted(self, question_id: str, wanted: str, *, by_visitor: bool) -> bool:
        with require().transaction() as cursor:
            row = cursor.execute(
                "SELECT state, wanted FROM visitor_questions WHERE id = %s", (question_id,)
            ).fetchone()
            if row is None or (by_visitor and row["state"] != "unknown"):
                return False
            if not (by_visitor and row["wanted"]):
                cursor.execute(
                    "UPDATE visitor_questions SET wanted = %s WHERE id = %s",
                    (wanted, question_id),
                )
            return True

    def delete(self, ids: list[str]) -> int:
        with require().transaction() as cursor:
            return sum(
                cursor.execute("DELETE FROM visitor_questions WHERE id = %s", (one,)).rowcount
                for one in set(ids)
            )

    def clear(self) -> None:
        require().execute("DELETE FROM visitor_questions")

    def all(self) -> list[QuestionRecord]:
        rows = require().fetchall(
            "SELECT * FROM visitor_questions ORDER BY asked_at DESC, id DESC"
        )
        return [
            QuestionRecord(
                id=row["id"],
                asked_at=row["asked_at"],
                question=row["question"],
                visitor=row["visitor"],
                state=row["state"],
                answered=bool(row["answered"]),
                provider=row["provider"],
                level_ids=loads(row["tier_ids"], []),
                document_ids=loads(row["document_ids"], []),
                mode=row["mode"],
                evidence=row["evidence"],
                wanted=row["wanted"],
            )
            for row in rows
        ]
