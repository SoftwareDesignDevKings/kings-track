"""Server-to-server integrations.

``POST /api/integrations/study-focus`` lets Kings-Talloc ask for the weakest Gradeo
topics of a batch of students, by email. It is read-only, needs the
``X-Integration-Key`` header to match ``STUDY_FOCUS_API_KEY`` (at least 32 characters
after trimming), and stays disabled (503) until that setting is configured. It never
uses ``require_auth``, so ``AUTH_MODE=local`` does not open it.
"""
import hmac
import logging
from datetime import datetime, timezone
from time import perf_counter
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator
from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes.courses import (
    _add_gradeo_topic_evidence,
    _discover_exam_prefixes,
    _split_csv_list,
    _strip_class_prefix,
    _summarise_gradeo_topic,
)
from app.config import settings
from app.db import get_db

logger = logging.getLogger("app.integrations")

MAX_EMAILS = 60
MAX_TOPICS = 5
MAX_QUESTIONS_PER_TOPIC = 2
MAX_BODY_BYTES = 16 * 1024
MIN_KEY_LENGTH = 32
NO_STORE = {"Cache-Control": "no-store"}

_short_key_warned = False


def _configured_key() -> str | None:
    """Return the trimmed integration key, or None when it is unset or too short to use."""
    global _short_key_warned
    key = settings.study_focus_api_key.strip()
    if not key:
        return None
    if len(key) < MIN_KEY_LENGTH:
        if not _short_key_warned:
            logger.warning(
                "study_focus_disabled reason=key_too_short min_length=%s "
                "(set STUDY_FOCUS_API_KEY to at least %s random characters)",
                MIN_KEY_LENGTH,
                MIN_KEY_LENGTH,
            )
            _short_key_warned = True
        return None
    return key


async def require_study_focus_key(x_integration_key: str | None = Header(None)) -> None:
    """Allow the request only when the integration is configured and the key matches."""
    key = _configured_key()
    if key is None:
        raise HTTPException(status_code=503, detail="Study focus integration is not configured", headers=NO_STORE)
    if not x_integration_key or not hmac.compare_digest(x_integration_key.encode("utf-8"), key.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid integration key", headers=NO_STORE)


router = APIRouter(
    prefix="/integrations",
    tags=["integrations"],
    dependencies=[Depends(require_study_focus_key)],
)


RequestedEmail = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=3, max_length=254)]


class StudyFocusRequest(BaseModel):
    emails: list[RequestedEmail] = Field(min_length=1, max_length=MAX_EMAILS)

    @field_validator("emails")
    @classmethod
    def normalise_emails(cls, emails: list[str]) -> list[str]:
        """Lower-case and de-duplicate, keeping request order."""
        for email in emails:
            if "@" not in email:
                raise ValueError("each email must contain @")
        return list(dict.fromkeys(email.lower() for email in emails))


async def _read_request(request: Request) -> StudyFocusRequest:
    """Read at most MAX_BODY_BYTES of body and validate it, without echoing submitted values."""
    content_length = request.headers.get("content-length")
    if content_length is not None and (not content_length.isdigit() or int(content_length) > MAX_BODY_BYTES):
        raise HTTPException(status_code=413, detail="Request body is too large", headers=NO_STORE)

    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Request body is too large", headers=NO_STORE)

    try:
        return StudyFocusRequest.model_validate_json(bytes(body))
    except ValidationError as exc:
        # Locations and messages only: pydantic's "input" and "ctx" would echo submitted values.
        errors = [{"loc": ["body", *error["loc"]], "msg": error["msg"]} for error in exc.errors()]
        raise HTTPException(status_code=422, detail=errors, headers=NO_STORE) from None


def _to_utc_iso(value: datetime | None) -> str | None:
    """Format as ISO 8601 UTC with a ``Z``. A naive datetime is taken to be UTC already."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def _match_students(db: AsyncSession, emails: list[str]) -> dict[str, int]:
    """Return {lower-cased email: user_id} for emails that belong to exactly one person
    who is a student in a whitelisted course. An email shared by two people is left unmatched."""
    result = await db.execute(
        text(
            """
            SELECT lower(u.email) AS email,
                   u.id,
                   EXISTS (
                       SELECT 1
                       FROM enrollments e
                       JOIN course_whitelist cw ON cw.course_id = e.course_id
                       WHERE e.user_id = u.id AND e.role = 'StudentEnrollment'
                   ) AS is_whitelisted_student
            FROM users u
            WHERE u.email IS NOT NULL
              AND lower(u.email) IN :emails
            """
        ).bindparams(bindparam("emails", expanding=True)),
        {"emails": emails},
    )
    people: dict[str, list[tuple[int, bool]]] = {}
    for email, user_id, is_whitelisted_student in result.fetchall():
        people.setdefault(email, []).append((user_id, bool(is_whitelisted_student)))
    return {
        email: matches[0][0]
        for email, matches in people.items()
        if len(matches) == 1 and matches[0][1]
    }


async def _load_topic_evidence(db: AsyncSession, user_ids: list[int]) -> list:
    """Load the marked, topic-tagged question parts for *user_ids* from their whitelisted courses.

    Stricter than the course topic-bands routes: only Gradeo classes explicitly mapped in
    ``gradeo_class_mappings`` to one of the student's whitelisted courses count, and the result
    must be filed against that course or against no course. A whitelisted course without a
    mapping contributes nothing. There is deliberately no fallback to classes found through
    results, because the importer's email mode can file an unrelated class's results against
    a student's only whitelisted course.

    Each sitting counts: rows are de-duplicated per (student, class exam assignment, question
    part), keeping the newest import and then the highest row id. The exam date is the exam
    session's end date, falling back to its start date.
    """
    result = await db.execute(
        text(
            """
            WITH student_classes AS (
                SELECT DISTINCT e.user_id, e.course_id, gcm.gradeo_class_id
                FROM enrollments e
                JOIN course_whitelist cw ON cw.course_id = e.course_id
                JOIN gradeo_class_mappings gcm ON gcm.canvas_course_id = e.course_id
                WHERE e.user_id IN :user_ids AND e.role = 'StudentEnrollment'
            )
            SELECT DISTINCT ON (gar.user_id, gaqr.gradeo_class_exam_assignment_id, gaqr.gradeo_question_part_id)
                gar.user_id,
                gcea.gradeo_marking_session_id,
                gcea.exam_name,
                gcea.class_name,
                gcm.gradeo_class_name,
                gcea.syllabus_title,
                COALESCE(ges.end_date, ges.start_date) AS exam_date,
                gaqr.question,
                gaqr.question_part,
                gaqr.question_link,
                gaqr.outcomes,
                gaqr.mark,
                gaqr.marks_available,
                gaqr.topics
            FROM gradeo_assignment_question_results gaqr
            JOIN gradeo_assignment_results gar
              ON gar.gradeo_class_exam_assignment_id = gaqr.gradeo_class_exam_assignment_id
             AND gar.gradeo_student_id = gaqr.gradeo_student_id
            JOIN gradeo_class_exam_assignments gcea
              ON gcea.id = gaqr.gradeo_class_exam_assignment_id
            JOIN gradeo_class_mappings gcm
              ON gcm.gradeo_class_id = gcea.gradeo_class_id
            LEFT JOIN gradeo_exam_sessions ges
              ON ges.gradeo_exam_session_id = gcea.gradeo_exam_session_id
            WHERE gar.user_id IN :user_ids
              AND gaqr.mark IS NOT NULL
              AND gaqr.marks_available IS NOT NULL
              AND gaqr.marks_available > 0
              AND gaqr.topics IS NOT NULL
              AND gaqr.topics <> ''
              AND EXISTS (
                  SELECT 1
                  FROM student_classes sc
                  WHERE sc.user_id = gar.user_id
                    AND sc.gradeo_class_id = gcea.gradeo_class_id
                    AND (gar.canvas_course_id = sc.course_id OR gar.canvas_course_id IS NULL)
              )
            ORDER BY gar.user_id, gaqr.gradeo_class_exam_assignment_id, gaqr.gradeo_question_part_id,
                     gaqr.last_imported_at DESC NULLS LAST, gaqr.id DESC
            """
        ).bindparams(bindparam("user_ids", expanding=True)),
        {"user_ids": user_ids},
    )
    return result.fetchall()


def _question_sort_key(entry: dict) -> tuple:
    """Lowest mark ratio first; ties newest exam date first (undated last), then exam, question, part."""
    exam_date = entry["_exam_date"]
    return (
        entry["mark"] / entry["marks_available"],
        exam_date is None,
        -exam_date.timestamp() if exam_date else 0,
        entry["exam"],
        entry["question"],
        entry["part"] or "",
    )


def _build_study_focus(rows: list) -> dict[int, dict]:
    """Group evidence rows into each student's weakest topics."""
    rows_by_student: dict[int, list] = {}
    for row in rows:
        rows_by_student.setdefault(row[0], []).append(row)

    focus: dict[int, dict] = {}
    for user_id, student_rows in rows_by_student.items():
        # Show exam titles the way the dashboard does: class-name prefix stripped.
        class_names = {name for row in student_rows for name in (row[3], row[4]) if name}
        class_names |= _discover_exam_prefixes(sorted({row[2] for row in student_rows}))

        aggregates: dict = {}
        questions: dict = {}
        last_result_at = None
        for row in student_rows:
            (
                _, marking_session_id, exam_name, _class_name, _mapped_class_name, syllabus, exam_date,
                question, question_part, question_link, outcomes, mark, marks_available, topics_raw,
            ) = row
            topics = _split_csv_list(topics_raw)
            if not topics:
                continue
            _add_gradeo_topic_evidence(
                aggregates, topics, mark, marks_available, marking_session_id,
                key=lambda topic, syllabus=syllabus: (syllabus, topic),
            )
            if exam_date is not None and (last_result_at is None or exam_date > last_result_at):
                last_result_at = exam_date
            entry = {
                "exam": _strip_class_prefix(exam_name, class_names),
                "question": question or "",
                "part": question_part,
                "mark": float(mark),
                "marks_available": float(marks_available),
                "outcomes": _split_csv_list(outcomes),
                "link": question_link,
                "_exam_date": exam_date,
            }
            for topic in topics:
                questions.setdefault((syllabus, topic), []).append(entry)

        topics_out = []
        for (syllabus, topic), aggregate in aggregates.items():
            summary = _summarise_gradeo_topic(aggregate)
            if summary is None:
                continue
            weakest = sorted(questions[(syllabus, topic)], key=_question_sort_key)[:MAX_QUESTIONS_PER_TOPIC]
            topics_out.append(
                {
                    "topic": topic,
                    "syllabus": syllabus,
                    # Band and confidence come from the unrounded score; score_pct is rounded for display.
                    "score_pct": round(summary["score_pct"] * 100, 1),
                    "predicted_band": summary["predicted_band"],
                    "confidence": summary["confidence"],
                    "exam_count": summary["exam_count"],
                    "part_count": summary["part_count"],
                    "marks_available": round(summary["available_marks"], 2),
                    "questions": [
                        {key: value for key, value in entry.items() if not key.startswith("_")}
                        for entry in weakest
                    ],
                }
            )
        topics_out.sort(
            key=lambda item: (
                item["score_pct"],
                -item["marks_available"],
                item["topic"],
                item["syllabus"] is None,
                item["syllabus"] or "",
            )
        )
        focus[user_id] = {
            "last_result_at": _to_utc_iso(last_result_at),
            "topics": topics_out[:MAX_TOPICS],
        }
    return focus


@router.post(
    "/study-focus",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": StudyFocusRequest.model_json_schema()}},
        }
    },
)
async def study_focus(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Return the weakest Gradeo topics for each requested student email.

    The key is checked (route dependency) before the body is read. Never returns names,
    SIS ids, other emails, marker names or feedback, class averages, or anything about
    students that were not requested.
    """
    started_at = perf_counter()
    payload = await _read_request(request)
    response.headers.update(NO_STORE)
    emails = payload.emails

    try:
        matched = await _match_students(db, emails)
        user_ids = sorted(set(matched.values()))
        rows = await _load_topic_evidence(db, user_ids) if user_ids else []
    except Exception as exc:
        # Never log the exception text: database errors include the query parameters (emails).
        logger.error(
            "study_focus_failed error=%s emails=%s duration_ms=%s",
            type(exc).__name__,
            len(emails),
            round((perf_counter() - started_at) * 1000, 1),
        )
        raise HTTPException(status_code=500, detail="Study focus is unavailable", headers=NO_STORE) from None

    focus = _build_study_focus(rows)
    students = []
    unmatched = []
    for email in emails:
        user_id = matched.get(email)
        if user_id is None:
            unmatched.append(email)
            continue
        student = focus.get(user_id, {"last_result_at": None, "topics": []})
        students.append({"email": email, **student})

    logger.info(
        "study_focus_request emails=%s matched=%s unmatched=%s duration_ms=%s",
        len(emails),
        len(students),
        len(unmatched),
        round((perf_counter() - started_at) * 1000, 1),
    )
    return {
        "generated_at": _to_utc_iso(datetime.now(timezone.utc)),
        "students": students,
        "unmatched": unmatched,
    }
