"""
Tests for POST /api/integrations/study-focus.
"""
import json
import logging
import time
from datetime import datetime, timezone

import pytest
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.routes import integrations
from app.config import settings as app_settings
from tests.conftest import cleanup, seed

URL = "/api/integrations/study-focus"
KEY = "test-study-focus-key-0123456789abcdef"  # 37 characters
HEADERS = {"X-Integration-Key": KEY}

EC_COURSE_ID = 77100  # whitelisted, mapped to EC_CLASS
SE_COURSE_ID = 77101  # whitelisted, mapped to SE_CLASS
MATHS_COURSE_ID = 77102  # NOT whitelisted, mapped to MATHS_CLASS
SE11_COURSE_ID = 77103  # whitelisted, mapped to SE11_CLASS
SEY_COURSE_ID = 77104  # whitelisted, NO mapping
COURSE_IDS = [EC_COURSE_ID, SE_COURSE_ID, MATHS_COURSE_ID, SE11_COURSE_ID, SEY_COURSE_ID]

ALICE_ID = 77110
BOB_ID = 77111
CARA_ID = 77112
TWIN_A_ID = 77113
TWIN_B_ID = 77114
DANA_ID = 77115
EVE_ID = 77116
TEACHER_ID = 77117
HANA_ID = 77118
IVY_ID = 77119
USER_IDS = [ALICE_ID, BOB_ID, CARA_ID, TWIN_A_ID, TWIN_B_ID, DANA_ID, EVE_ID, TEACHER_ID, HANA_ID, IVY_ID]

ALICE_EMAIL = "Alice.Student@Kings.edu.au"
BOB_EMAIL = "bob.other@kings.edu.au"
CARA_EMAIL = "cara@kings.edu.au"
DANA_EMAIL = "dana@kings.edu.au"
EVE_EMAIL = "eve@kings.edu.au"
TEACHER_EMAIL = "teacher@kings.edu.au"
HANA_EMAIL = "hana@kings.edu.au"
IVY_EMAIL = "ivy@kings.edu.au"

EC_CLASS = "sf-class-ec"
SE_CLASS = "sf-class-se"
MATHS_CLASS = "sf-class-maths"
SE11_CLASS = "sf-class-se11"
HISTORY_CLASS = "sf-class-history"
CLASS_IDS = [EC_CLASS, SE_CLASS, MATHS_CLASS, SE11_CLASS, HISTORY_CLASS]

GS_ALICE = "sf-gs-alice"
GS_BOB = "sf-gs-bob"
GS_TWIN = "sf-gs-twin"
GS_EVE = "sf-gs-eve"
GS_HANA = "sf-gs-hana"
GS_IVY = "sf-gs-ivy"
GRADEO_STUDENT_IDS = [GS_ALICE, GS_BOB, GS_TWIN, GS_EVE, GS_HANA, GS_IVY]

# gradeo_class_exam_assignments ids (explicit, far above the serial sequence)
EC_EXAM_1 = 7710001
EC_EXAM_2 = 7710002
EC_AWAITING = 7710003
SE_EXAM = 7710004
SE11_EXAM = 7710005
MATHS_EXAM_1 = 7710006
MATHS_EXAM_2 = 7710007
EVE_EXAM = 7710008
HISTORY_EXAM = 7710009
ASSIGNMENT_IDS = [
    EC_EXAM_1, EC_EXAM_2, EC_AWAITING, SE_EXAM, SE11_EXAM, MATHS_EXAM_1, MATHS_EXAM_2, EVE_EXAM, HISTORY_EXAM,
]

FEEDBACK_TEXT = "FEEDBACK-SECRET-TEXT"
MARKER_NAME = "MARKER-SECRET-NAME"
CLASS_AVERAGE = 61.37


@pytest.fixture
def integration_key(monkeypatch):
    monkeypatch.setattr(app_settings, "study_focus_api_key", KEY)


@pytest.fixture(autouse=True)
def study_focus_data():
    for course_id, name, code in [
        (EC_COURSE_ID, "12 Enterprise Computing", "12ENCX_2026"),
        (SE_COURSE_ID, "12 Software Engineering", "12SENX_2026"),
        (MATHS_COURSE_ID, "12 Mathematics Advanced", "12MAAX_2026"),
        (SE11_COURSE_ID, "11 Software Engineering", "11SENX_2026"),
        (SEY_COURSE_ID, "12 Software Engineering Y", "12SENY_2026"),
    ]:
        seed(
            "INSERT INTO courses (id, name, course_code, workflow_state, synced_at, total_students) "
            "VALUES (:id, :name, :code, 'available', now(), 0) ON CONFLICT (id) DO NOTHING",
            {"id": course_id, "name": name, "code": code},
        )
    for course_id in [EC_COURSE_ID, SE_COURSE_ID, SE11_COURSE_ID, SEY_COURSE_ID]:
        seed("INSERT INTO course_whitelist (course_id) VALUES (:id) ON CONFLICT DO NOTHING", {"id": course_id})

    for user_id, name, email, sis_id in [
        (ALICE_ID, "Alice Example", ALICE_EMAIL, "SIS-ALICE-77110"),
        (BOB_ID, "Robert Otherstudent", BOB_EMAIL, "SIS-BOB-77111"),
        (CARA_ID, "Cara Noresults", CARA_EMAIL, "SIS-CARA-77112"),
        (TWIN_A_ID, "Twin One", "Twin@kings.edu.au", "SIS-TWIN-77113"),
        (TWIN_B_ID, "Twin Two", "twin@KINGS.edu.au", "SIS-TWIN-77114"),
        (DANA_ID, "Dana Mathsonly", DANA_EMAIL, "SIS-DANA-77115"),
        (EVE_ID, "Eve Manytopics", EVE_EMAIL, "SIS-EVE-77116"),
        (TEACHER_ID, "Terry Teacher", TEACHER_EMAIL, "SIS-TEACHER-77117"),
        (HANA_ID, "Hana Unmapped", HANA_EMAIL, "SIS-HANA-77118"),
        (IVY_ID, "Ivy Resitter", IVY_EMAIL, "SIS-IVY-77119"),
    ]:
        seed(
            "INSERT INTO users (id, name, sortable_name, email, sis_id) "
            "VALUES (:id, :name, :name, :email, :sis_id) ON CONFLICT (id) DO NOTHING",
            {"id": user_id, "name": name, "email": email, "sis_id": sis_id},
        )

    enrollment_id = 7712000
    for course_id, user_id, role in [
        (EC_COURSE_ID, ALICE_ID, "StudentEnrollment"),
        (SE_COURSE_ID, ALICE_ID, "StudentEnrollment"),
        (MATHS_COURSE_ID, ALICE_ID, "StudentEnrollment"),
        (SE11_COURSE_ID, ALICE_ID, "StudentEnrollment"),
        (EC_COURSE_ID, BOB_ID, "StudentEnrollment"),
        (EC_COURSE_ID, CARA_ID, "StudentEnrollment"),
        (EC_COURSE_ID, TWIN_A_ID, "StudentEnrollment"),
        (EC_COURSE_ID, TWIN_B_ID, "StudentEnrollment"),
        (MATHS_COURSE_ID, DANA_ID, "StudentEnrollment"),
        (EC_COURSE_ID, EVE_ID, "StudentEnrollment"),
        (EC_COURSE_ID, TEACHER_ID, "TeacherEnrollment"),
        (SEY_COURSE_ID, HANA_ID, "StudentEnrollment"),
        (EC_COURSE_ID, IVY_ID, "StudentEnrollment"),
    ]:
        enrollment_id += 1
        seed(
            "INSERT INTO enrollments (id, course_id, user_id, role, enrollment_state) "
            "VALUES (:id, :course_id, :user_id, :role, 'active') ON CONFLICT (id) DO NOTHING",
            {"id": enrollment_id, "course_id": course_id, "user_id": user_id, "role": role},
        )

    for class_id, name in [
        (EC_CLASS, "12ENC"),
        (SE_CLASS, "12SEN"),
        (MATHS_CLASS, "12MAA"),
        (SE11_CLASS, "11SEN"),
        (HISTORY_CLASS, "12HIS"),
    ]:
        seed(
            "INSERT INTO gradeo_classes (gradeo_class_id, name, normalized_name) VALUES (:id, :name, :name)",
            {"id": class_id, "name": name},
        )
    for course_id, class_id, class_name in [
        (EC_COURSE_ID, EC_CLASS, "12ENC"),
        (SE_COURSE_ID, SE_CLASS, "12SEN"),
        (MATHS_COURSE_ID, MATHS_CLASS, "12MAA"),
        (SE11_COURSE_ID, SE11_CLASS, "11SEN"),
    ]:
        seed(
            "INSERT INTO gradeo_class_mappings (canvas_course_id, gradeo_class_id, gradeo_class_name) "
            "VALUES (:course_id, :class_id, :class_name)",
            {"course_id": course_id, "class_id": class_id, "class_name": class_name},
        )

    for gradeo_student_id, name, email, user_id in [
        (GS_ALICE, "Alice Example", ALICE_EMAIL.lower(), ALICE_ID),
        (GS_BOB, "Robert Otherstudent", BOB_EMAIL, BOB_ID),
        (GS_TWIN, "Twin One", "twin@kings.edu.au", TWIN_A_ID),
        (GS_EVE, "Eve Manytopics", EVE_EMAIL, EVE_ID),
        (GS_HANA, "Hana Unmapped", HANA_EMAIL, HANA_ID),
        (GS_IVY, "Ivy Resitter", IVY_EMAIL, IVY_ID),
    ]:
        seed(
            "INSERT INTO gradeo_students (gradeo_student_id, name, email, matched_user_id) "
            "VALUES (:id, :name, :email, :user_id)",
            {"id": gradeo_student_id, "name": name, "email": email, "user_id": user_id},
        )

    # (assignment, class, exam name, class name, syllabus, session start, session end)
    for assignment_id, class_id, exam_name, class_name, syllabus, start_date, end_date in [
        (EC_EXAM_1, EC_CLASS, "12ENC_Cycle5", "12ENC", "Enterprise Computing",
         "2026-09-30T00:00:00Z", "2026-10-01T03:00:00Z"),
        # Start date only: the exam date falls back to it.
        (EC_EXAM_2, EC_CLASS, "12ENC_Cycle6", "12ENC", "Enterprise Computing", "2026-10-25T00:00:00Z", None),
        (EC_AWAITING, EC_CLASS, "12ENC_Cycle7", "12ENC", "Enterprise Computing", None, "2026-11-29T00:00:00Z"),
        (SE_EXAM, SE_CLASS, "12SEN_Cycle6", "12SEN", "Software Engineering", None, "2026-09-01T00:00:00Z"),
        (SE11_EXAM, SE11_CLASS, "11SEN_Cycle3", "11SEN", "Software Engineering", None, "2026-10-20T00:00:00Z"),
        (MATHS_EXAM_1, MATHS_CLASS, "12MAA_Cycle6", "12MAA", "Mathematics Advanced", None, "2026-11-30T00:00:00Z"),
        (MATHS_EXAM_2, MATHS_CLASS, "12MAA_Cycle7", "12MAA", "Mathematics Advanced", None, "2026-11-30T00:00:00Z"),
        (EVE_EXAM, EC_CLASS, "12ENC_Cycle8", "12ENC", "Enterprise Computing", "no-session", None),
        (HISTORY_EXAM, HISTORY_CLASS, "12HIS_Cycle2", "12HIS", "Modern History", None, "2026-11-28T00:00:00Z"),
    ]:
        exam_id = f"sf-exam-{assignment_id}"
        session_id = None if start_date == "no-session" else f"sf-exam-session-{assignment_id}"
        seed(
            "INSERT INTO gradeo_exam_definitions (gradeo_exam_id, title) VALUES (:id, :title)",
            {"id": exam_id, "title": exam_name},
        )
        if session_id:
            seed(
                "INSERT INTO gradeo_exam_sessions (gradeo_exam_session_id, gradeo_exam_id, start_date, end_date) "
                "VALUES (:id, :exam_id, :start_date, :end_date)",
                {"id": session_id, "exam_id": exam_id, "start_date": start_date, "end_date": end_date},
            )
        seed(
            "INSERT INTO gradeo_class_exam_assignments "
            "(id, gradeo_class_id, gradeo_marking_session_id, gradeo_exam_id, gradeo_exam_session_id, exam_name, "
            "class_name, class_average, syllabus_title) "
            "VALUES (:id, :class_id, :marking_session_id, :exam_id, :exam_session_id, :exam_name, :class_name, "
            ":class_average, :syllabus)",
            {
                "id": assignment_id,
                "class_id": class_id,
                "marking_session_id": f"sf-session-{assignment_id}",
                "exam_id": exam_id,
                "exam_session_id": session_id,
                "exam_name": exam_name,
                "class_name": class_name,
                "class_average": CLASS_AVERAGE,
                "syllabus": syllabus,
            },
        )

    # Alice: results across her whitelisted courses, plus some that must be ignored
    _result(EC_EXAM_1, GS_ALICE, ALICE_ID, EC_COURSE_ID)
    _part(EC_EXAM_1, GS_ALICE, "a-p1", "Spreadsheets", None, 2, 2, "Data Science,Intelligent Systems",
          imported_at="2026-11-01T01:02:03Z")
    _part(EC_EXAM_1, GS_ALICE, "a-p2", "Neural networks", "Part B", 0, 8, "Intelligent Systems",
          outcomes="EC-12-04, EC-12-05", link="https://example.test/question/a-p2",
          imported_at="2026-11-01T01:02:03Z")
    _part(EC_EXAM_1, GS_ALICE, "a-ignored-unmarked", "Unmarked", "A", None, 4, "Ignored Topic")
    _part(EC_EXAM_1, GS_ALICE, "a-ignored-zero", "Zero marks", "A", 0, 0, "Ignored Topic")
    _part(EC_EXAM_1, GS_ALICE, "a-ignored-blank-topic", "No topic", "A", 3, 3, "")
    _part(EC_EXAM_1, GS_ALICE, "a-ignored-null-topic", "Null topic", "A", 2, 2, None)
    _part(EC_EXAM_1, GS_ALICE, "a-ignored-unsubmitted", "Not submitted", "A", None, 3, "Ignored Topic",
          answer_submitted=False)

    # Filed against no course (student is in several whitelisted courses) — still counts for the EC class.
    _result(EC_EXAM_2, GS_ALICE, ALICE_ID, None)
    _part(EC_EXAM_2, GS_ALICE, "a-p3", "Data cleaning", "A", 1, 3, "Data Science",
          imported_at="2026-11-02T00:00:00Z")

    _result(EC_AWAITING, GS_ALICE, ALICE_ID, EC_COURSE_ID, status="awaiting_marking")
    _part(EC_AWAITING, GS_ALICE, "a-ignored-awaiting", "Awaiting", "A", None, 6, "Ignored Topic")

    _result(SE_EXAM, GS_ALICE, ALICE_ID, SE_COURSE_ID)
    _part(SE_EXAM, GS_ALICE, "a-p4", "Threat modelling", "A", 1, 4, "Secure Software",
          imported_at="2026-11-03T00:00:00Z")
    _part(SE_EXAM, GS_ALICE, "a-p5", "Data structures", "A", 3, 4, "Data Science",
          imported_at="2026-11-03T00:00:00Z")

    _result(SE11_EXAM, GS_ALICE, ALICE_ID, SE11_COURSE_ID)
    _part(SE11_EXAM, GS_ALICE, "a-p6", "Input validation", "A", 2, 4, "Secure Software",
          imported_at="2026-11-04T05:06:07Z")

    # Non-whitelisted maths course: filed against it, and filed against no course.
    _result(MATHS_EXAM_1, GS_ALICE, ALICE_ID, MATHS_COURSE_ID)
    _part(MATHS_EXAM_1, GS_ALICE, "a-maths-1", "Derivatives", "A", 0, 5, "Calculus",
          imported_at="2026-11-20T00:00:00Z")
    _result(MATHS_EXAM_2, GS_ALICE, ALICE_ID, None)
    _part(MATHS_EXAM_2, GS_ALICE, "a-maths-2", "Dice", "A", 0, 5, "Probability",
          imported_at="2026-11-20T00:00:00Z")

    # Other students in the same class
    _result(EC_EXAM_1, GS_BOB, BOB_ID, EC_COURSE_ID, student_name="Robert Otherstudent")
    _part(EC_EXAM_1, GS_BOB, "a-p2", "Neural networks", "Part B", 7, 8, "Intelligent Systems")
    _result(EC_EXAM_1, GS_TWIN, TWIN_A_ID, EC_COURSE_ID, student_name="Twin One")
    _part(EC_EXAM_1, GS_TWIN, "a-p2", "Neural networks", "Part B", 1, 8, "Intelligent Systems")

    yield

    cleanup(
        "DELETE FROM gradeo_assignment_question_results WHERE gradeo_class_exam_assignment_id = ANY(:ids)",
        {"ids": ASSIGNMENT_IDS},
    )
    cleanup(
        "DELETE FROM gradeo_assignment_results WHERE gradeo_class_exam_assignment_id = ANY(:ids)",
        {"ids": ASSIGNMENT_IDS},
    )
    cleanup("DELETE FROM gradeo_class_exam_assignments WHERE id = ANY(:ids)", {"ids": ASSIGNMENT_IDS})
    exam_ids = [f"sf-exam-{assignment_id}" for assignment_id in ASSIGNMENT_IDS]
    cleanup("DELETE FROM gradeo_exam_sessions WHERE gradeo_exam_id = ANY(:ids)", {"ids": exam_ids})
    cleanup("DELETE FROM gradeo_exam_definitions WHERE gradeo_exam_id = ANY(:ids)", {"ids": exam_ids})
    cleanup("DELETE FROM gradeo_class_mappings WHERE gradeo_class_id = ANY(:ids)", {"ids": CLASS_IDS})
    cleanup("DELETE FROM gradeo_classes WHERE gradeo_class_id = ANY(:ids)", {"ids": CLASS_IDS})
    cleanup("DELETE FROM gradeo_students WHERE gradeo_student_id = ANY(:ids)", {"ids": GRADEO_STUDENT_IDS})
    cleanup("DELETE FROM course_whitelist WHERE course_id = ANY(:ids)", {"ids": COURSE_IDS})
    cleanup("DELETE FROM enrollments WHERE course_id = ANY(:ids)", {"ids": COURSE_IDS})
    cleanup("DELETE FROM users WHERE id = ANY(:ids)", {"ids": USER_IDS})
    cleanup("DELETE FROM courses WHERE id = ANY(:ids)", {"ids": COURSE_IDS})


def _result(assignment_id, gradeo_student_id, user_id, course_id, status="scored", student_name="Alice Example"):
    seed(
        "INSERT INTO gradeo_assignment_results "
        "(gradeo_class_exam_assignment_id, gradeo_student_id, canvas_course_id, user_id, student_name, status, "
        "class_average, answer_submitted_count, unmarked_question_count, last_imported_at) "
        "VALUES (:assignment_id, :gradeo_student_id, :course_id, :user_id, :student_name, :status, "
        ":class_average, 0, 0, now())",
        {
            "assignment_id": assignment_id,
            "gradeo_student_id": gradeo_student_id,
            "course_id": course_id,
            "user_id": user_id,
            "student_name": student_name,
            "status": status,
            "class_average": CLASS_AVERAGE,
        },
    )


def _part(
    assignment_id,
    gradeo_student_id,
    part_id,
    question,
    question_part,
    mark,
    marks_available,
    topics,
    outcomes=None,
    link=None,
    imported_at="2026-11-10T00:00:00Z",
    answer_submitted=True,
):
    seed(
        "INSERT INTO gradeo_assignment_question_results "
        "(gradeo_class_exam_assignment_id, gradeo_student_id, gradeo_question_id, gradeo_question_part_id, "
        "question, question_part, question_link, mark, marks_available, answer_submitted, feedback, "
        "marker_name, marker_id, outcomes, topics, last_imported_at) "
        "VALUES (:assignment_id, :gradeo_student_id, :part_id, :part_id, :question, :question_part, :link, "
        ":mark, :marks_available, :answer_submitted, :feedback, :marker_name, 'marker-1', :outcomes, :topics, "
        ":imported_at)",
        {
            "assignment_id": assignment_id,
            "gradeo_student_id": gradeo_student_id,
            "part_id": part_id,
            "question": question,
            "question_part": question_part,
            "link": link,
            "mark": mark,
            "marks_available": marks_available,
            "answer_submitted": answer_submitted,
            "feedback": FEEDBACK_TEXT,
            "marker_name": MARKER_NAME,
            "outcomes": outcomes,
            "topics": topics,
            "imported_at": imported_at,
        },
    )


def _topics_by_key(student: dict) -> dict:
    return {(topic["syllabus"], topic["topic"]): topic for topic in student["topics"]}


# ---------------------------------------------------------------------------
# Key check
# ---------------------------------------------------------------------------

def test_study_focus_disabled_when_key_unset_even_with_local_auth(app_client, monkeypatch):
    monkeypatch.setattr(app_settings, "auth_mode", "local")

    for configured in ["", "   \n"]:
        monkeypatch.setattr(app_settings, "study_focus_api_key", configured)
        for headers in [{}, HEADERS, {"X-Integration-Key": ""}]:
            resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers=headers)
            assert resp.status_code == 503
            assert resp.json() == {"detail": "Study focus integration is not configured"}
            assert resp.headers["cache-control"] == "no-store"


def test_study_focus_disabled_when_key_too_short(app_client, monkeypatch, caplog):
    short_key = "s" * 31
    monkeypatch.setattr(app_settings, "study_focus_api_key", short_key)
    monkeypatch.setattr(integrations, "_short_key_warned", False)

    with caplog.at_level(logging.WARNING, logger="app.integrations"):
        for _ in range(2):
            resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers={"X-Integration-Key": short_key})
            assert resp.status_code == 503
            assert resp.json() == {"detail": "Study focus integration is not configured"}

    warnings = [record for record in caplog.records if record.name == "app.integrations"]
    assert len(warnings) == 1
    assert "key_too_short" in warnings[0].getMessage()
    assert short_key not in caplog.text


def test_study_focus_trims_configured_key(app_client, monkeypatch):
    monkeypatch.setattr(app_settings, "study_focus_api_key", f"  {KEY}\n")
    resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200


def test_study_focus_rejects_missing_or_wrong_key(app_client, integration_key, monkeypatch):
    monkeypatch.setattr(app_settings, "auth_mode", "local")

    for headers in [{}, {"X-Integration-Key": ""}, {"X-Integration-Key": "wrong"}, {"X-Integration-Key": KEY + "x"}]:
        resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers=headers)
        assert resp.status_code == 401
        assert resp.json() == {"detail": "Invalid integration key"}
        assert resp.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("content", [b'{"emails": []}', b"{not json", b"x" * (64 * 1024)])
def test_study_focus_checks_key_before_reading_body(app_client, integration_key, content):
    resp = app_client.post(
        URL, content=content, headers={"X-Integration-Key": "wrong", "Content-Type": "application/json"}
    )
    assert resp.status_code == 401


def test_study_focus_checks_configuration_before_reading_body(app_client, monkeypatch):
    monkeypatch.setattr(app_settings, "study_focus_api_key", "")
    resp = app_client.post(URL, content=b"{not json", headers={"Content-Type": "application/json"})
    assert resp.status_code == 503


def test_study_focus_does_not_use_browser_auth_override(app_client, integration_key):
    """The conftest overrides require_auth with a teacher; the route must still demand the key."""
    resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers={"Authorization": "Bearer anything"})
    assert resp.status_code == 401


def test_study_focus_accepts_right_key(app_client, integration_key):
    resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"
    data = resp.json()
    assert set(data) == {"generated_at", "students", "unmatched"}
    assert data["generated_at"].endswith("Z")


# ---------------------------------------------------------------------------
# Body handling and validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "body",
    [
        {"emails": []},
        {"emails": [f"student{i}@kings.edu.au" for i in range(61)]},
        {"emails": [123]},
        {"emails": [None]},
        {"emails": [["a@b.c"]]},
        {"emails": ["no-at-sign"]},
        {"emails": ["a@"]},
        {"emails": ["   "]},
        {"emails": ["x" * 250 + "@k.au"]},
        {"emails": "alice@kings.edu.au"},
        {},
    ],
)
def test_study_focus_rejects_invalid_body(app_client, integration_key, body):
    resp = app_client.post(URL, json=body, headers=HEADERS)
    assert resp.status_code == 422
    assert resp.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("content", [b"{not json", b"", b"[]", b'"alice@kings.edu.au"'])
def test_study_focus_rejects_malformed_json(app_client, integration_key, content):
    resp = app_client.post(URL, content=content, headers={**HEADERS, "Content-Type": "application/json"})
    assert resp.status_code == 422
    assert resp.headers["cache-control"] == "no-store"


def test_study_focus_validation_errors_never_echo_emails(app_client, integration_key):
    submitted = ["hidden.person@kings.edu.au", "no-at-sign-secret-value", 5]
    resp = app_client.post(URL, json={"emails": submitted}, headers=HEADERS)
    assert resp.status_code == 422
    assert resp.headers["cache-control"] == "no-store"
    assert "hidden.person" not in resp.text
    assert "no-at-sign-secret-value" not in resp.text
    for error in resp.json()["detail"]:
        assert set(error) == {"loc", "msg"}
        assert error["loc"][0] == "body"

    too_many = [f"listed{i}@kings.edu.au" for i in range(61)]
    resp = app_client.post(URL, json={"emails": too_many}, headers=HEADERS)
    assert resp.status_code == 422
    assert "listed" not in resp.text


def test_study_focus_rejects_oversize_body(app_client, integration_key):
    padded = json.dumps({"emails": [ALICE_EMAIL], "padding": "x" * (16 * 1024)}).encode()
    resp = app_client.post(URL, content=padded, headers={**HEADERS, "Content-Type": "application/json"})
    assert resp.status_code == 413
    assert resp.headers["cache-control"] == "no-store"
    assert ALICE_EMAIL not in resp.text

    # No Content-Length (chunked): the cap applies to the bytes actually read.
    def chunks():
        yield b'{"emails": ["' + ALICE_EMAIL.encode() + b'"], "padding": "'
        for _ in range(20):
            yield b"x" * 1024
        yield b'"}'

    resp = app_client.post(URL, content=chunks(), headers={**HEADERS, "Content-Type": "application/json"})
    assert resp.status_code == 413
    assert resp.headers["cache-control"] == "no-store"


def test_study_focus_accepts_body_at_cap(app_client, integration_key):
    body = json.dumps({"emails": [ALICE_EMAIL]})
    body = body[:-1] + ', "padding": "' + "x" * (16 * 1024 - len(body) - 15) + '"}'
    assert len(body.encode()) == 16 * 1024
    resp = app_client.post(URL, content=body.encode(), headers={**HEADERS, "Content-Type": "application/json"})
    assert resp.status_code == 200


def test_study_focus_accepts_sixty_emails(app_client, integration_key):
    emails = [f"student{i}@kings.edu.au" for i in range(59)] + [ALICE_EMAIL]
    resp = app_client.post(URL, json={"emails": emails}, headers=HEADERS)
    assert resp.status_code == 200
    data = resp.json()
    assert [student["email"] for student in data["students"]] == [ALICE_EMAIL.lower()]
    assert len(data["unmatched"]) == 59


# ---------------------------------------------------------------------------
# Failures
# ---------------------------------------------------------------------------

def test_study_focus_database_error_logs_no_emails(app_client, integration_key, monkeypatch, caplog):
    async def failing_execute(self, statement, params=None, *args, **kwargs):
        raise ProgrammingError(str(statement), params, Exception(f"boom near {params}"))

    monkeypatch.setattr(AsyncSession, "execute", failing_execute)

    with caplog.at_level(logging.DEBUG):
        resp = app_client.post(URL, json={"emails": [ALICE_EMAIL, CARA_EMAIL]}, headers=HEADERS)

    assert resp.status_code == 500
    assert resp.json() == {"detail": "Study focus is unavailable"}
    assert resp.headers["cache-control"] == "no-store"
    assert "alice.student" not in caplog.text.lower()
    assert CARA_EMAIL not in caplog.text
    failures = [record for record in caplog.records if record.name == "app.integrations"]
    assert len(failures) == 1
    assert "error=ProgrammingError" in failures[0].getMessage()
    assert failures[0].exc_info is None


def test_to_utc_iso_treats_naive_datetime_as_utc(monkeypatch):
    monkeypatch.setenv("TZ", "Australia/Sydney")
    time.tzset()
    try:
        assert integrations._to_utc_iso(datetime(2026, 12, 4, 1, 2, 3)) == "2026-12-04T01:02:03Z"
        assert integrations._to_utc_iso(datetime(2026, 12, 4, 1, 2, 3, tzinfo=timezone.utc)) == "2026-12-04T01:02:03Z"
        assert integrations._to_utc_iso(None) is None
    finally:
        monkeypatch.undo()
        time.tzset()


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def test_study_focus_matches_case_insensitively_and_dedupes(app_client, integration_key):
    resp = app_client.post(
        URL,
        json={"emails": [CARA_EMAIL.upper(), "  ALICE.STUDENT@kings.edu.au ", ALICE_EMAIL, "alice.student@KINGS.EDU.AU"]},
        headers=HEADERS,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert [student["email"] for student in data["students"]] == [CARA_EMAIL, ALICE_EMAIL.lower()]
    assert data["unmatched"] == []


def test_study_focus_lists_unmatched_in_request_order(app_client, integration_key):
    resp = app_client.post(
        URL,
        json={"emails": ["Nobody@kings.edu.au", CARA_EMAIL, DANA_EMAIL, TEACHER_EMAIL, "twin@kings.edu.au"]},
        headers=HEADERS,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert [student["email"] for student in data["students"]] == [CARA_EMAIL]
    # Dana is only in a non-whitelisted course, the teacher is not a student, the twins share an email.
    assert data["unmatched"] == ["nobody@kings.edu.au", DANA_EMAIL, TEACHER_EMAIL, "twin@kings.edu.au"]


def test_study_focus_student_without_results(app_client, integration_key):
    resp = app_client.post(URL, json={"emails": [CARA_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["students"] == [{"email": CARA_EMAIL, "last_result_at": None, "topics": []}]


def test_study_focus_treats_shared_email_as_unmatched(app_client, integration_key):
    resp = app_client.post(URL, json={"emails": ["TWIN@kings.edu.au"]}, headers=HEADERS)
    assert resp.status_code == 200
    data = resp.json()
    assert data["students"] == []
    assert data["unmatched"] == ["twin@kings.edu.au"]


# ---------------------------------------------------------------------------
# Topics
# ---------------------------------------------------------------------------

def test_study_focus_aggregates_whitelisted_courses_only(app_client, integration_key):
    resp = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    alice = resp.json()["students"][0]

    assert [(topic["syllabus"], topic["topic"], topic["score_pct"]) for topic in alice["topics"]] == [
        ("Enterprise Computing", "Intelligent Systems", 11.1),
        ("Software Engineering", "Secure Software", 37.5),
        ("Enterprise Computing", "Data Science", 50.0),
        ("Software Engineering", "Data Science", 75.0),
    ]
    # Maths is not whitelisted (whether filed against the maths course or against no course),
    # and unmarked, unsubmitted, zero-mark, awaiting-marking and topic-less parts are ignored.
    topic_names = {topic["topic"] for topic in alice["topics"]}
    assert not topic_names & {"Calculus", "Probability", "Ignored Topic"}
    # Latest exam date among the rows used: Cycle6 has only a start date. The awaiting-marking
    # and maths exams are later but contribute no rows.
    assert alice["last_result_at"] == "2026-10-25T00:00:00Z"

    topics = _topics_by_key(alice)
    # Same syllabus and topic across two whitelisted, mapped courses.
    secure = topics[("Software Engineering", "Secure Software")]
    assert secure["exam_count"] == 2
    assert secure["part_count"] == 2
    assert secure["marks_available"] == 8.0
    assert secure["predicted_band"] == 1
    assert secure["confidence"] == "medium"
    assert [question["exam"] for question in secure["questions"]] == ["Cycle6", "Cycle3"]

    intelligent = topics[("Enterprise Computing", "Intelligent Systems")]
    assert intelligent["part_count"] == 2
    assert intelligent["questions"] == [
        {
            "exam": "Cycle5",
            "question": "Neural networks",
            "part": "Part B",
            "mark": 0.0,
            "marks_available": 8.0,
            "outcomes": ["EC-12-04", "EC-12-05"],
            "link": "https://example.test/question/a-p2",
        },
        {
            # The part's own mark and marks, not its split shares.
            "exam": "Cycle5",
            "question": "Spreadsheets",
            "part": None,
            "mark": 2.0,
            "marks_available": 2.0,
            "outcomes": [],
            "link": None,
        },
    ]


def test_study_focus_ignores_classes_not_mapped_to_a_whitelisted_course(app_client, integration_key):
    """Email-mode import files an unrelated, unmapped class's result against the student's only
    whitelisted course. That course has no mapping, so it must contribute nothing."""
    _result(HISTORY_EXAM, GS_HANA, HANA_ID, SEY_COURSE_ID, student_name="Hana Unmapped")
    _part(HISTORY_EXAM, GS_HANA, "h-p1", "Cold War", "A", 1, 10, "Cold War")

    resp = app_client.post(URL, json={"emails": [HANA_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    assert resp.json()["students"] == [{"email": HANA_EMAIL, "last_result_at": None, "topics": []}]


def test_study_focus_counts_the_same_part_in_two_exams(app_client, integration_key):
    for assignment_id, imported_at in [(EC_EXAM_1, "2026-11-09T00:00:00Z"), (EC_EXAM_2, "2026-11-01T00:00:00Z")]:
        _result(assignment_id, GS_IVY, IVY_ID, EC_COURSE_ID, student_name="Ivy Resitter")
        _part(assignment_id, GS_IVY, "bank-q1", "Bank question", "A", 1, 2, "Bank Topic", imported_at=imported_at)

    resp = app_client.post(URL, json={"emails": [IVY_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    ivy = resp.json()["students"][0]
    assert len(ivy["topics"]) == 1
    bank = ivy["topics"][0]
    assert (bank["topic"], bank["part_count"], bank["exam_count"], bank["marks_available"], bank["score_pct"]) == (
        "Bank Topic", 2, 2, 4.0, 50.0,
    )
    # Equal mark ratio: the newer exam date first, whatever the import times.
    assert [question["exam"] for question in bank["questions"]] == ["Cycle6", "Cycle5"]
    assert ivy["last_result_at"] == "2026-10-25T00:00:00Z"


def test_study_focus_split_matches_existing_topic_bands(app_client, integration_key):
    focus = app_client.post(URL, json={"emails": [ALICE_EMAIL]}, headers=HEADERS)
    assert focus.status_code == 200
    topics = _topics_by_key(focus.json()["students"][0])

    course_bands = app_client.get(f"/api/courses/{EC_COURSE_ID}/gradeo/topic-bands")
    group_bands = app_client.get("/api/courses/group/12ENC/gradeo/topic-bands")
    assert course_bands.status_code == 200
    assert group_bands.status_code == 200

    for bands in [course_bands.json(), group_bands.json()]:
        alice = next(student for student in bands["students"] if student["id"] == ALICE_ID)
        assert set(alice["topics"]) == {"Data Science", "Intelligent Systems"}
        for topic_name, existing in alice["topics"].items():
            ours = topics[("Enterprise Computing", topic_name)]
            assert ours["score_pct"] == round(existing["score_pct"] * 100, 1)
            assert ours["predicted_band"] == existing["predicted_band"]
            assert ours["confidence"] == existing["confidence"]
            assert ours["exam_count"] == existing["exam_count"]
            assert ours["part_count"] == existing["part_count"]
            assert ours["marks_available"] == pytest.approx(existing["available_marks"])

    # Data Science: 1 of 1 (half of the 2/2 two-topic part) + 1 of 3 = 2 of 4 across two exams
    data_science = course_bands.json()["students"]
    data_science = next(student for student in data_science if student["id"] == ALICE_ID)["topics"]["Data Science"]
    assert data_science["earned_marks"] == pytest.approx(2.0)
    assert data_science["available_marks"] == pytest.approx(4.0)
    assert data_science["predicted_band"] == 2
    assert data_science["confidence"] == "medium"
    assert topics[("Enterprise Computing", "Data Science")]["score_pct"] == 50.0


def test_study_focus_orders_weakest_first_and_caps(app_client, integration_key):
    _result(EVE_EXAM, GS_EVE, EVE_ID, EC_COURSE_ID, student_name="Eve Manytopics")
    for part_id, question, mark, available, topic in [
        ("e-delta-2", "Delta Q2", 0, 1, "T Delta"),
        ("e-delta-1", "Delta Q1", 0, 1, "T Delta"),
        ("e-delta-3", "Delta Q3", 1, 4, "T Delta"),
        ("e-beta-2", "Beta Two", 1, 4, "T Beta"),
        ("e-beta-1", "Beta One", 1, 4, "T Beta"),
        ("e-alpha", "Alpha", 1, 4, "T Alpha"),
        ("e-zeta", "Zeta", 1, 2, "T Zeta"),
        ("e-theta", "Theta", 1, 2, "T Theta"),
        ("e-epsilon", "Epsilon", 3, 5, "T Epsilon"),
        ("e-gamma", "Gamma", 3, 4, "T Gamma"),
        ("e-eta", "Eta", 9, 10, "T Eta"),
    ]:
        _part(EVE_EXAM, GS_EVE, part_id, question, "A", mark, available, topic)

    resp = app_client.post(URL, json={"emails": [EVE_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    eve = resp.json()["students"][0]

    assert [(topic["topic"], topic["score_pct"], topic["marks_available"]) for topic in eve["topics"]] == [
        ("T Delta", 16.7, 6.0),
        ("T Beta", 25.0, 8.0),  # ties Alpha on score; more marks available first
        ("T Alpha", 25.0, 4.0),
        ("T Theta", 50.0, 2.0),  # ties Zeta on score and marks; by name
        ("T Zeta", 50.0, 2.0),
    ]
    topics = {topic["topic"]: topic for topic in eve["topics"]}
    # Lowest mark ratio first; same exam (same date), so then by question name; at most two.
    assert [question["question"] for question in topics["T Delta"]["questions"]] == ["Delta Q1", "Delta Q2"]
    assert [question["question"] for question in topics["T Beta"]["questions"]] == ["Beta One", "Beta Two"]
    assert all(len(topic["questions"]) <= 2 for topic in eve["topics"])
    # Eve's only exam has no exam session, so there is no exam date.
    assert eve["last_result_at"] is None


def test_study_focus_never_returns_forbidden_fields(app_client, integration_key):
    resp = app_client.post(URL, json={"emails": [ALICE_EMAIL, CARA_EMAIL]}, headers=HEADERS)
    assert resp.status_code == 200
    body = resp.text
    data = json.loads(body)
    assert len(data["students"]) == 2

    for forbidden in [
        "Alice Example",
        "Cara Noresults",
        "Robert Otherstudent",
        "Twin One",
        "Eve Manytopics",
        "SIS-ALICE-77110",
        "SIS-CARA-77112",
        "SIS-BOB-77111",
        BOB_EMAIL,
        "twin@kings.edu.au",
        DANA_EMAIL,
        EVE_EMAIL,
        TEACHER_EMAIL,
        FEEDBACK_TEXT,
        MARKER_NAME,
        "marker-1",
        str(CLASS_AVERAGE),
        GS_ALICE,
        str(ALICE_ID),
        "feedback",
        "marker",
        "class_average",
        "sis",
        "name",
    ]:
        assert forbidden not in body, forbidden

    # Bob's 7/8 on the shared question must not change Alice's numbers.
    intelligent = _topics_by_key(data["students"][0])[("Enterprise Computing", "Intelligent Systems")]
    assert intelligent["score_pct"] == 11.1
