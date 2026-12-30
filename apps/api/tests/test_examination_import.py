"""Stage A: historical result import, approval, atomic apply and reversal.

The API tests use the shared test client. The two concurrency tests use
independent sessions on the disposable test database, because a race cannot be
observed through one savepoint-bound session. No production data is touched.
"""

from __future__ import annotations

import csv
import io
import os
import threading
import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import create_engine, delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.auth.service import hash_password
from app.models.academic import (
    AcademicPeriod,
    ClassSection,
    ClassSectionProgramOffering,
    Course,
    Enrollment,
    ProgramOffering,
)
from app.models.admission import AcademicAdmission, AcademicAdmissionStatusHistory
from app.models.examination import Examination, ExaminationResult, ExaminationSection
from app.models.examination_import import (
    ExaminationImportBatch,
    ExaminationImportRow,
)
from app.models.identity import Role, Student, User
from app.services.examination_import import (
    ImportFileError,
    apply_batch,
    approve_batch,
    preview_import,
)

API = "/api/v1/examination-imports"
LOGIN = "/api/v1/auth/login"

TODAY = date.today()
TEST_URL = os.environ.get(
    "SYCUMAIN_TEST_DATABASE_URL",
    "postgresql://portal:portal@localhost:5434/school_portal_test_v2",
)
_thread_engine = create_engine(TEST_URL, pool_pre_ping=True)
ThreadSession = sessionmaker(bind=_thread_engine, autoflush=False)


def _login(client, email: str) -> None:
    response = client.post(LOGIN, json={"email": email, "password": "password123"})
    assert response.status_code == 200, response.text


def _mk_user(db, *, role_name: str, tag: str) -> User:
    user = User(
        email=f"imp-{tag}-{uuid.uuid4().hex[:8]}@test.local",
        username=f"imp-{tag}-{uuid.uuid4().hex[:8]}",
        hashed_password=hash_password("password123"),
        full_name=f"Import {tag}",
        is_active=True,
    )
    db.add(user)
    db.flush()
    role = db.query(Role).filter(Role.name == role_name).first()
    assert role is not None
    user.roles.append(role)
    db.flush()
    return user


def _mk_student(db, tag: str) -> Student:
    user = _mk_user(db, role_name="STUDENT", tag=tag)
    student = Student(
        user_id=user.id,
        student_id=f"IM-{tag.upper()}-{uuid.uuid4().hex[:6]}",
        first_name="Import",
        last_name=tag,
        status="ACTIVE",
    )
    db.add(student)
    db.flush()
    return student


class World:
    """One verified historical context with one or more students."""

    def __init__(self, db, tag: str, *, student_count: int = 1):
        self.tag = tag
        self.manager = _mk_user(db, role_name="MANAGEMENT", tag=f"{tag}-mgr")
        self.admin = _mk_user(db, role_name="ADMIN", tag=f"{tag}-adm")
        self.period = AcademicPeriod(
            name=f"Import {tag}",
            code=f"IP-{uuid.uuid4().hex[:6].upper()}",
            start_date=TODAY - timedelta(days=500),
            end_date=TODAY - timedelta(days=200),
            status="COMPLETED",
        )
        db.add(self.period)
        db.flush()
        self.course = Course(
            code=f"IC-{uuid.uuid4().hex[:6].upper()}",
            name=f"Import Course {tag}",
            program_id=None,
            credits=None,
        )
        db.add(self.course)
        db.flush()
        self.offering = ProgramOffering(
            academic_period_id=self.period.id,
            source_id=f"IO-{uuid.uuid4().hex[:6]}",
            source_key=f"io-{uuid.uuid4().hex[:10]}",
            name=f"Offering {tag}",
        )
        db.add(self.offering)
        db.flush()
        self.section = ClassSection(
            course_id=self.course.id,
            academic_period_id=self.period.id,
            section_code="A",
            status="ACTIVE",
        )
        db.add(self.section)
        db.flush()
        db.add(
            ClassSectionProgramOffering(
                class_section_id=self.section.id,
                program_offering_id=self.offering.id,
            )
        )
        db.flush()
        self.students: list[Student] = []
        for index in range(student_count):
            student = _mk_student(db, f"{tag}-{index}")
            db.add(
                Enrollment(
                    student_id=student.id,
                    class_section_id=self.section.id,
                    status="COMPLETED",
                )
            )
            db.add(
                AcademicAdmission(
                    student_id=student.id,
                    admission_intake_id=self.period.id,
                    admitted_program_id=None,
                    admitted_program_offering_id=self.offering.id,
                    current_program_id=None,
                    status="COMPLETED",
                    initial_status="COMPLETED",
                    verification_status="VERIFIED",
                    ended_at=datetime.now(UTC),
                    end_reason="Completed the programme",
                    created_by_id=self.manager.id,
                )
            )
            db.flush()
            self.students.append(student)
        self.exam = Examination(
            title=f"Import final {tag}",
            examination_type="FINAL",
            course_id=self.course.id,
            academic_period_id=self.period.id,
            program_offering_id=self.offering.id,
            exam_date=TODAY - timedelta(days=210),
            start_time=time(9, 0),
            end_time=time(11, 0),
            location=f"Hall {tag}",
            max_score=100,
            status="SCHEDULED",
            created_by_id=self.manager.id,
        )
        db.add(self.exam)
        db.flush()
        db.add(
            ExaminationSection(
                examination_id=self.exam.id, class_section_id=self.section.id
            )
        )
        db.flush()


def _csv(rows: list[list[str]], header: list[str] | None = None) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header or ["student_id", "score", "letter_grade", "note"])
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8")


def _preview(client, exam_id, rows, *, reference="REG-TEST-001", header=None):
    return client.post(
        f"{API}/preview",
        params={"examination_id": str(exam_id), "source_reference": reference},
        files={"file": ("results.csv", _csv(rows, header), "text/csv")},
    )


def _approve(client, batch, *, digest=None, preview_digest=None, reference="APP-1"):
    return client.post(
        f"{API}/{batch['id']}/approval",
        json={
            "source_sha256": digest or batch["source_sha256"],
            "preview_sha256": preview_digest or batch["preview_sha256"],
            "approval_reference": reference,
        },
    )


def _apply(client, batch, *, confirm=True, skip_invalid=False):
    return client.post(
        f"{API}/{batch['id']}/apply",
        params={"confirm": confirm, "skip_invalid": skip_invalid},
    )


class TestPreview:
    def test_template_has_the_expected_columns(self, client, db_session):
        world = World(db_session, "template")
        db_session.commit()
        _login(client, world.manager.email)
        response = client.get(f"{API}/template")
        assert response.status_code == 200
        body = response.text
        for column in ("student_id", "score", "letter_grade", "note", "section_code"):
            assert column in body

    def test_preview_writes_rows_but_no_results(self, client, db_session):
        world = World(db_session, "preview-ok")
        db_session.commit()
        _login(client, world.manager.email)

        response = _preview(
            client,
            world.exam.id,
            [[world.students[0].student_id, "81.5", "B", "register"]],
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "READY"
        assert body["total"] == 1
        assert body["valid"] == 1
        assert body["rows"][0]["status"] == "VALID"
        assert db_session.query(ExaminationResult).count() == 0

    def test_preview_reports_unknown_and_duplicate_students(self, client, db_session):
        world = World(db_session, "preview-bad")
        db_session.commit()
        _login(client, world.manager.email)

        response = _preview(
            client,
            world.exam.id,
            [
                ["NO-SUCH-STUDENT", "50", "", ""],
                [world.students[0].student_id, "60", "", ""],
                [world.students[0].student_id, "61", "", ""],
            ],
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["valid"] == 1
        assert body["failed"] == 2
        codes = [row["outcome_code"] for row in body["rows"]]
        assert "IMPORT_STUDENT_NOT_FOUND" in codes
        assert "IMPORT_DUPLICATE_STUDENT" in codes

    def test_preview_refuses_a_published_examination(self, client, db_session):
        world = World(db_session, "preview-published")
        world.exam.published_at = datetime.now(UTC)
        world.exam.published_by_id = world.admin.id
        db_session.commit()
        _login(client, world.manager.email)

        response = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "IMPORT_EXAM_PUBLISHED"

    def test_route_is_not_captured_by_the_examination_uuid_route(
        self, client, db_session
    ):
        world = World(db_session, "route")
        db_session.commit()
        _login(client, world.manager.email)
        response = client.get(API)
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 0


class TestApproval:
    def test_manager_cannot_approve(self, client, db_session):
        world = World(db_session, "approve-mgr")
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        ).json()

        response = _approve(client, batch)
        assert response.status_code == 403

    def test_admin_approves_a_frozen_preview(self, client, db_session):
        world = World(db_session, "approve-ok")
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        ).json()
        _login(client, world.admin.email)

        response = _approve(client, batch)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "APPROVED"
        assert response.json()["approval_reference"] == "APP-1"

    def test_digest_mismatch_is_refused(self, client, db_session):
        world = World(db_session, "approve-digest")
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        ).json()
        _login(client, world.admin.email)

        response = _approve(client, batch, digest="a" * 64)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IMPORT_DIGEST_MISMATCH"

    def test_self_approval_is_refused(self, client, db_session):
        world = World(db_session, "approve-self")
        db_session.commit()
        _login(client, world.admin.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        ).json()

        response = _approve(client, batch)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "IMPORT_SELF_APPROVAL"


class TestApply:
    def test_apply_before_approval_is_refused(self, client, db_session):
        world = World(db_session, "apply-early")
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        ).json()

        response = _apply(client, batch)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IMPORT_NOT_APPROVED"

    def test_apply_writes_results_and_refuses_a_second_apply(
        self, client, db_session
    ):
        world = World(db_session, "apply-ok")
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "81.5", "B", ""]]
        ).json()
        _login(client, world.admin.email)
        assert _approve(client, batch).status_code == 200
        _login(client, world.manager.email)

        response = _apply(client, batch)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "APPLIED"
        assert body["imported"] == 1

        again = _apply(client, batch)
        assert again.status_code == 409
        assert db_session.query(ExaminationResult).count() == 1

    def test_error_rows_need_explicit_skip(self, client, db_session):
        world = World(db_session, "apply-errors")
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client,
            world.exam.id,
            [
                ["NO-SUCH-STUDENT", "50", "", ""],
                [world.students[0].student_id, "60", "", ""],
            ],
        ).json()
        _login(client, world.admin.email)
        assert _approve(client, batch).status_code == 200
        _login(client, world.manager.email)

        refused = _apply(client, batch)
        assert refused.status_code == 422
        assert refused.json()["error"]["code"] == "IMPORT_HAS_ERROR_ROWS"

        applied = _apply(client, batch, skip_invalid=True)
        assert applied.status_code == 200, applied.text
        assert applied.json()["imported"] == 1
        assert applied.json()["failed"] == 1

    def test_a_failed_apply_leaves_no_partial_results(
        self, client, db_session
    ):
        world = World(db_session, "apply-atomic", student_count=2)
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client,
            world.exam.id,
            [
                [world.students[0].student_id, "60", "", ""],
                [world.students[1].student_id, "61", "", ""],
            ],
        ).json()
        _login(client, world.admin.email)
        assert _approve(client, batch).status_code == 200

        # A later writer records the second student's result after approval.
        # Apply then fails on that row; the first student must not remain.
        db_session.add(
            ExaminationResult(
                examination_id=world.exam.id,
                student_id=world.students[1].id,
                score=61,
                recorded_by_id=world.manager.id,
            )
        )
        db_session.commit()
        _login(client, world.manager.email)

        response = _apply(client, batch)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "EXAM_RESULT_ALREADY_RECORDED"
        remaining = (
            db_session.query(ExaminationResult)
            .filter(ExaminationResult.examination_id == world.exam.id)
            .all()
        )
        assert len(remaining) == 1
        assert remaining[0].student_id == world.students[1].id

        fresh_batch = db_session.get(ExaminationImportBatch, uuid.UUID(batch["id"]))
        db_session.refresh(fresh_batch)
        assert fresh_batch.status == "APPROVED"


class TestReversal:
    def _applied(self, client, db_session, tag: str):
        world = World(db_session, tag)
        db_session.commit()
        _login(client, world.manager.email)
        batch = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "C", ""]]
        ).json()
        _login(client, world.admin.email)
        assert _approve(client, batch).status_code == 200
        _login(client, world.manager.email)
        applied = _apply(client, batch)
        assert applied.status_code == 200, applied.text
        return world, applied.json()

    def test_reversal_keeps_result_rows_and_history(self, client, db_session):
        world, batch = self._applied(client, db_session, "reverse-ok")

        response = client.post(
            f"{API}/{batch['id']}/reversal",
            json={
                "reason": "The source register belongs to another intake.",
                "confirm_sha256": batch["source_sha256"],
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "REVERSED"
        assert body["total"] == 1

        result = (
            db_session.query(ExaminationResult)
            .filter(ExaminationResult.examination_id == world.exam.id)
            .one()
        )
        assert result.score == 70
        assert result.reversed_at is not None
        assert result.reversal_reason

    def test_reversal_after_publication_is_refused(self, client, db_session):
        world, batch = self._applied(client, db_session, "reverse-published")
        _login(client, world.admin.email)
        assert client.post(f"/api/v1/examinations/{world.exam.id}/publication").status_code == 200

        _login(client, world.manager.email)
        response = client.post(
            f"{API}/{batch['id']}/reversal",
            json={
                "reason": "Attempt to reverse a published batch.",
                "confirm_sha256": batch["source_sha256"],
            },
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IMPORT_EXAM_PUBLISHED"

    def test_reversal_after_a_correction_is_refused(self, client, db_session):
        world, batch = self._applied(client, db_session, "reverse-corrected")
        result = (
            db_session.query(ExaminationResult)
            .filter(ExaminationResult.examination_id == world.exam.id)
            .one()
        )

        _login(client, world.manager.email)
        corrected = client.post(
            f"/api/v1/examinations/{world.exam.id}/results/{result.id}/corrections",
            json={
                "score": 75,
                "reason": "The marker transposed two digits on the sheet.",
            },
        )
        assert corrected.status_code == 201, corrected.text

        response = client.post(
            f"{API}/{batch['id']}/reversal",
            json={
                "reason": "Attempt to reverse a corrected batch.",
                "confirm_sha256": batch["source_sha256"],
            },
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "IMPORT_RESULT_CORRECTED"

    def test_a_reversed_result_can_be_imported_again(self, client, db_session):
        world, batch = self._applied(client, db_session, "reverse-reimport")
        client.post(
            f"{API}/{batch['id']}/reversal",
            json={
                "reason": "The batch was reversed for a corrected register.",
                "confirm_sha256": batch["source_sha256"],
            },
        )

        second = _preview(
            client,
            world.exam.id,
            [[world.students[0].student_id, "88", "A", "corrected register"]],
            reference="REG-TEST-002",
        )
        assert second.status_code == 200, second.text
        assert second.json()["valid"] == 1
        _login(client, world.admin.email)
        assert _approve(client, second.json()).status_code == 200
        _login(client, world.manager.email)
        applied = _apply(client, second.json())
        assert applied.status_code == 200, applied.text

        results = (
            db_session.query(ExaminationResult)
            .filter(ExaminationResult.examination_id == world.exam.id)
            .all()
        )
        assert len(results) == 2
        live = [row for row in results if row.reversed_at is None]
        assert len(live) == 1
        assert float(live[0].score) == 88.0

    def test_a_second_live_result_is_still_blocked(self, client, db_session):
        world, batch = self._applied(client, db_session, "index-required")
        # The partial unique index must still refuse a duplicate live row; only
        # a reversed row may sit beside a new live one.
        db_session.add(
            ExaminationResult(
                examination_id=world.exam.id,
                student_id=world.students[0].id,
                score=99,
                recorded_by_id=world.manager.id,
            )
        )
        with pytest.raises(IntegrityError):
            db_session.commit()
        db_session.rollback()


class TestPermissions:
    def test_teacher_cannot_preview(self, client, db_session):
        world = World(db_session, "teacher")
        teacher = _mk_user(db_session, role_name="TEACHER", tag="teacher")
        db_session.commit()
        _login(client, teacher.email)
        response = _preview(
            client, world.exam.id, [[world.students[0].student_id, "70", "", ""]]
        )
        assert response.status_code == 403


# ── Concurrency ────────────────────────────────────────────────────────────


class RaceWorld:
    """Committed fixture for tests that need independent sessions."""

    def __init__(self, tag: str):
        self.db = ThreadSession()
        w = World(self.db, tag, student_count=1)
        self.world = w
        self.db.commit()
        self.ids = {
            "manager": w.manager.id,
            "admin": w.admin.id,
            "students": [s.id for s in w.students],
            "world": w,
        }

    def close(self):
        try:
            w = self.world
            db = self.db
            exam_id = w.exam.id
            batch_ids = [
                row[0]
                for row in db.query(ExaminationImportBatch.id)
                .filter(ExaminationImportBatch.examination_id == exam_id)
                .all()
            ]
            # audit_logs is append-only by database trigger, and its actor FKs
            # keep these test users in place. Both are harmless additions to a
            # disposable database; everything this fixture owns is removed.
            if batch_ids:
                db.execute(
                    delete(ExaminationImportRow).where(
                        ExaminationImportRow.batch_id.in_(batch_ids)
                    )
                )
                db.execute(
                    delete(ExaminationImportBatch).where(
                        ExaminationImportBatch.id.in_(batch_ids)
                    )
                )
            db.execute(
                delete(ExaminationResult).where(
                    ExaminationResult.examination_id == exam_id
                )
            )
            db.execute(
                delete(ExaminationSection).where(
                    ExaminationSection.examination_id == exam_id
                )
            )
            db.execute(delete(Examination).where(Examination.id == exam_id))
            student_ids = self.ids["students"]
            db.execute(
                delete(Enrollment).where(Enrollment.student_id.in_(student_ids))
            )
            admission_ids = [
                row[0]
                for row in db.query(AcademicAdmission.id)
                .filter(AcademicAdmission.student_id.in_(student_ids))
                .all()
            ]
            if admission_ids:
                db.execute(
                    delete(AcademicAdmissionStatusHistory).where(
                        AcademicAdmissionStatusHistory.admission_id.in_(admission_ids)
                    )
                )
            db.execute(
                delete(AcademicAdmission).where(
                    AcademicAdmission.student_id.in_(student_ids)
                )
            )
            db.execute(delete(Student).where(Student.id.in_(student_ids)))
            db.execute(
                delete(ClassSectionProgramOffering).where(
                    ClassSectionProgramOffering.class_section_id == w.section.id
                )
            )
            db.execute(delete(ClassSection).where(ClassSection.id == w.section.id))
            db.execute(
                delete(ProgramOffering).where(ProgramOffering.id == w.offering.id)
            )
            db.execute(delete(Course).where(Course.id == w.course.id))
            db.execute(delete(AcademicPeriod).where(AcademicPeriod.id == w.period.id))
            db.commit()
        finally:
            self.db.close()

    def preview(self):
        batch = preview_import(
            self.db,
            examination_id=self.world.exam.id,
            source_name="race.csv",
            source_reference="RACE-001",
            raw=_csv([[self.world.students[0].student_id, "70", "", ""]]),
            actor=self.world.manager,
        )
        return batch.id

    def approve(self, batch_id):
        batch = self.db.get(ExaminationImportBatch, batch_id)
        approve_batch(
            self.db,
            batch_id,
            source_sha256=batch.source_sha256,
            preview_sha256=batch.preview_sha256,
            approval_reference="RACE-APP",
            actor=self.world.admin,
        )


def _session_apply(batch_id, manager_id):
    db = ThreadSession()
    try:
        actor = db.get(User, manager_id)
        apply_batch(db, batch_id, actor, skip_invalid=False)
        return "applied"
    except ImportFileError as exc:
        return exc.code
    finally:
        db.close()


class TestConcurrency:
    def test_two_simultaneous_applies_produce_one_result(self):
        fixture = RaceWorld("race-apply")
        try:
            batch_id = fixture.preview()
            fixture.approve(batch_id)

            results: list[str] = []
            barrier = threading.Barrier(2)

            def run():
                barrier.wait()
                results.append(_session_apply(batch_id, fixture.ids["manager"]))

            threads = [threading.Thread(target=run) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)

            assert sorted(results) == ["IMPORT_NOT_APPROVED", "applied"], results
            db = ThreadSession()
            try:
                count = (
                    db.query(ExaminationResult)
                    .filter(
                        ExaminationResult.examination_id
                        == fixture.world.exam.id
                    )
                    .count()
                )
                assert count == 1
                batch = db.get(ExaminationImportBatch, batch_id)
                assert batch.status == "APPLIED"
            finally:
                db.close()
        finally:
            fixture.close()

    def test_approval_and_apply_race_never_skips_approval(self):
        fixture = RaceWorld("race-approve")
        try:
            batch_id = fixture.preview()
            outcome: list[str] = []
            barrier = threading.Barrier(2)

            def run_apply():
                barrier.wait()
                outcome.append(_session_apply(batch_id, fixture.ids["manager"]))

            def run_approve():
                barrier.wait()
                db = ThreadSession()
                try:
                    batch = db.get(ExaminationImportBatch, batch_id)
                    actor = db.get(User, fixture.ids["admin"])
                    approve_batch(
                        db,
                        batch_id,
                        source_sha256=batch.source_sha256,
                        preview_sha256=batch.preview_sha256,
                        approval_reference="RACE-APP",
                        actor=actor,
                    )
                    outcome.append("approved")
                except Exception as exc:  # noqa: BLE001 - raced state is asserted below
                    outcome.append(type(exc).__name__)
                finally:
                    db.close()

            threads = [
                threading.Thread(target=run_apply),
                threading.Thread(target=run_approve),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)

            db = ThreadSession()
            try:
                batch = db.get(ExaminationImportBatch, batch_id)
                count = (
                    db.query(ExaminationResult)
                    .filter(
                        ExaminationResult.examination_id
                        == fixture.world.exam.id
                    )
                    .count()
                )
                # Legal outcomes: apply refused before approval, or approval
                # committed first and apply succeeded. A result may never exist
                # without approval, and approval may never be skipped.
                if count:
                    assert batch.status == "APPLIED"
                    assert batch.approved_by_id is not None
                else:
                    assert batch.status in ("READY", "APPROVED")
                    assert "applied" not in outcome
            finally:
                db.close()
        finally:
            fixture.close()
