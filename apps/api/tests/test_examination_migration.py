"""Stage B: historical examination eligibility and the approved-write boundary.

These tests pin two things at once:

* the ordinary result endpoint keeps its rule — a student whose admission has
  ended still cannot receive a result, and still cannot see the examination;
* the migration service accepts a historical result only with a completed
  enrollment, a verified terminal admission in the same intake, a section that
  teaches the course and serves the programme, and a second-person approval over
  exact checksums.

No HTTP route is added in Stage B, so the migration tests call the service
directly. That is deliberate: the boundary exists before its importer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.auth.service import hash_password
from app.models.academic import (
    AcademicPeriod,
    ClassSection,
    ClassSectionProgramOffering,
    Course,
    Enrollment,
    ProgramOffering,
)
from app.models.admission import AcademicAdmission, AcademicPlacement
from app.models.audit import AuditLog
from app.models.examination import Examination, ExaminationResult, ExaminationSection
from app.models.identity import Role, Student, User
from app.schemas.examination import ResultCreate
from app.services.examination import ExaminationError
from app.services.examination_migration import (
    MigrationAuthorization,
    record_historical_result,
    resolve_historical_eligibility,
)

API = "/api/v1/examinations"
LOGIN = "/api/v1/auth/login"

MANAGEMENT = "management@school.portal"
ADMIN = "admin@school.portal"

TODAY = date.today()
SHA_A = "a" * 64
SHA_B = "b" * 64


def _login(client, email: str) -> None:
    response = client.post(LOGIN, json={"email": email, "password": "password123"})
    assert response.status_code == 200, response.text


def _mk_user(db, *, role_name: str, tag: str) -> User:
    user = User(
        email=f"hist-{tag}-{uuid.uuid4().hex[:8]}@test.local",
        username=f"hist-{tag}-{uuid.uuid4().hex[:8]}",
        hashed_password=hash_password("password123"),
        full_name=f"Hist {tag}",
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
        student_id=f"HX-{tag.upper()}-{uuid.uuid4().hex[:6]}",
        first_name="Hist",
        last_name=tag,
        status="ACTIVE",
    )
    db.add(student)
    db.flush()
    return student


def _mk_period(db, tag: str) -> AcademicPeriod:
    period = AcademicPeriod(
        name=f"Historic {tag}",
        code=f"HP-{uuid.uuid4().hex[:6].upper()}",
        start_date=TODAY - timedelta(days=400),
        end_date=TODAY - timedelta(days=100),
        status="COMPLETED",
    )
    db.add(period)
    db.flush()
    return period


def _mk_course(db, tag: str) -> Course:
    course = Course(
        code=f"HC-{uuid.uuid4().hex[:6].upper()}",
        name=f"Historic Course {tag}",
        program_id=None,
        credits=None,
    )
    db.add(course)
    db.flush()
    return course


def _mk_offering(db, period: AcademicPeriod, tag: str) -> ProgramOffering:
    offering = ProgramOffering(
        academic_period_id=period.id,
        source_id=f"HO-{tag}-{uuid.uuid4().hex[:6]}",
        source_key=f"ho-{tag}-{uuid.uuid4().hex[:10]}",
        name=f"Offering {tag}",
    )
    db.add(offering)
    db.flush()
    return offering


def _mk_section(db, course: Course, period: AcademicPeriod, label: str) -> ClassSection:
    section = ClassSection(
        course_id=course.id,
        academic_period_id=period.id,
        section_code=label,
        status="ACTIVE",
    )
    db.add(section)
    db.flush()
    return section


def _link(db, section: ClassSection, offering: ProgramOffering) -> None:
    db.add(
        ClassSectionProgramOffering(
            class_section_id=section.id,
            program_offering_id=offering.id,
        )
    )
    db.flush()


def _mk_admission(
    db,
    student: Student,
    offering: ProgramOffering,
    *,
    status: str = "COMPLETED",
    verification: str = "VERIFIED",
    ended: bool = True,
    actor: User,
) -> AcademicAdmission:
    admission = AcademicAdmission(
        student_id=student.id,
        admission_intake_id=offering.academic_period_id,
        admitted_program_id=None,
        admitted_program_offering_id=offering.id,
        current_program_id=None,
        status=status,
        initial_status=status,
        # The schema only permits an unverified episode when it was
        # reconstructed; a new admission must be verified.
        record_origin=("MIGRATED" if verification != "VERIFIED" else "NEW_ADMISSION"),
        verification_status=verification,
        ended_at=datetime.now(UTC) if ended else None,
        end_reason=(
            "Completed the programme" if status == "COMPLETED" else "Administrative end"
        )
        if ended
        else None,
        created_by_id=actor.id,
    )
    db.add(admission)
    db.flush()
    return admission


def _mk_placement(
    db, student: Student, admission: AcademicAdmission, offering: ProgramOffering, actor: User
) -> AcademicPlacement:
    placement = AcademicPlacement(
        student_id=student.id,
        admission_id=admission.id,
        academic_period_id=offering.academic_period_id,
        program_offering_id=offering.id,
        is_earlier_intake_placement=False,
        effective_from=TODAY - timedelta(days=380),
        created_by_id=actor.id,
    )
    db.add(placement)
    db.flush()
    return placement


def _mk_exam(
    db,
    course: Course,
    period: AcademicPeriod,
    section: ClassSection,
    actor: User,
    *,
    offering: ProgramOffering | None = None,
    published: bool = False,
    cancelled: bool = False,
    max_score: float | None = 100,
    tag: str = "exam",
) -> Examination:
    examination = Examination(
        title=f"Historic final {tag}",
        examination_type="FINAL",
        course_id=course.id,
        academic_period_id=period.id,
        program_offering_id=offering.id if offering else None,
        exam_date=TODAY - timedelta(days=120),
        start_time=time(9, 0),
        end_time=time(11, 0),
        location=f"Hall {tag}",
        max_score=max_score,
        status="CANCELLED" if cancelled else "SCHEDULED",
        published_at=datetime.now(UTC) if published else None,
        published_by_id=actor.id if published else None,
        cancelled_at=datetime.now(UTC) if cancelled else None,
        cancelled_by_id=actor.id if cancelled else None,
        cancellation_reason="Venue unavailable" if cancelled else None,
        created_by_id=actor.id,
    )
    db.add(examination)
    db.flush()
    db.add(
        ExaminationSection(
            examination_id=examination.id, class_section_id=section.id
        )
    )
    db.flush()
    return examination


def _authorization(
    examination: Examination,
    *,
    creator: User,
    approver: User,
    **overrides,
) -> MigrationAuthorization:
    values = {
        "examination_id": examination.id,
        "academic_period_id": examination.academic_period_id,
        "source_reference": "REG-2025-FALL-001",
        "source_sha256": SHA_A,
        "preview_sha256": SHA_B,
        "created_by_id": creator.id,
        "approved_by_id": approver.id,
        "status": "APPROVED",
    }
    values.update(overrides)
    return MigrationAuthorization(**values)


class _World:
    """One coherent historical record: period, programme, section, student."""

    def __init__(self, db, tag: str):
        self.manager = _mk_user(db, role_name="MANAGEMENT", tag=f"{tag}-mgr")
        self.admin = _mk_user(db, role_name="ADMIN", tag=f"{tag}-adm")
        self.period = _mk_period(db, tag)
        self.course = _mk_course(db, tag)
        self.offering = _mk_offering(db, self.period, f"{tag}-a")
        self.other_offering = _mk_offering(db, self.period, f"{tag}-b")
        self.section = _mk_section(db, self.course, self.period, "A")
        _link(db, self.section, self.offering)
        self.student = _mk_student(db, tag)
        self.enrollment = Enrollment(
            student_id=self.student.id,
            class_section_id=self.section.id,
            status="COMPLETED",
        )
        db.add(self.enrollment)
        db.flush()


class TestNormalPathUnchanged:
    def test_completed_admission_is_still_refused(self, client, db_session):
        world = _World(db_session, "normal-refuse")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        world.enrollment.status = "ENROLLED"
        exam = _mk_exam(
            db_session, world.course, world.period, world.section, world.manager
        )
        db_session.commit()

        _login(client, MANAGEMENT)
        response = client.post(
            f"{API}/{exam.id}/results",
            json={"student_id": str(world.student.id), "score": 75},
        )
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "EXAM_STUDENT_NOT_ELIGIBLE"

    def test_live_admission_is_still_accepted(self, client, db_session):
        world = _World(db_session, "normal-live")
        world.enrollment.status = "ENROLLED"
        exam = _mk_exam(
            db_session, world.course, world.period, world.section, world.manager
        )
        db_session.commit()

        _login(client, MANAGEMENT)
        response = client.post(
            f"{API}/{exam.id}/results",
            json={"student_id": str(world.student.id), "score": 75},
        )
        assert response.status_code == 201, response.text

    def test_student_still_cannot_see_the_examination(self, client, db_session):
        world = _World(db_session, "normal-me")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        _mk_exam(db_session, world.course, world.period, world.section, world.manager)
        db_session.commit()

        _login(client, world.student.user.email)
        response = client.get(f"{API}/me")
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 0


class TestHistoricalEligibility:
    def test_valid_history_is_eligible(self, db_session):
        world = _World(db_session, "eligible")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.eligible is True
        assert outcome.code is None
        assert outcome.enrollment_id == world.enrollment.id
        assert outcome.evidence["programme_proof"] == "ADMISSION"

    def test_placement_can_prove_a_changed_programme(self, db_session):
        world = _World(db_session, "placement")
        admission = _mk_admission(
            db_session,
            world.student,
            world.other_offering,
            actor=world.manager,
        )
        _mk_placement(
            db_session, world.student, admission, world.offering, world.manager
        )
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.eligible is True
        assert outcome.evidence["programme_proof"] == "PLACEMENT"

    def test_unfinished_enrollment_is_refused(self, db_session):
        world = _World(db_session, "enrolled-only")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        world.enrollment.status = "ENROLLED"
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_ENROLLMENT_NOT_COMPLETED"

    def test_admission_from_another_intake_is_refused(self, db_session):
        world = _World(db_session, "wrong-intake")
        other_period = _mk_period(db_session, "wrong-intake-other")
        other_offering = _mk_offering(db_session, other_period, "wrong-intake")
        _mk_admission(
            db_session, world.student, other_offering, actor=world.manager
        )
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_ADMISSION_WRONG_INTAKE"

    def test_unverified_admission_is_refused(self, db_session):
        world = _World(db_session, "unverified")
        _mk_admission(
            db_session,
            world.student,
            world.offering,
            verification="UNVERIFIED",
            actor=world.manager,
        )
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_ADMISSION_UNVERIFIED"

    def test_live_admission_is_not_history(self, db_session):
        world = _World(db_session, "live-admission")
        _mk_admission(
            db_session,
            world.student,
            world.offering,
            status="ADMITTED",
            ended=False,
            actor=world.manager,
        )
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_ADMISSION_NOT_TERMINAL"

    def test_section_must_serve_the_exam_offering(self, db_session):
        world = _World(db_session, "wrong-offering")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.other_offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_SECTION_WRONG_OFFERING"

    def test_programme_must_be_proven(self, db_session):
        world = _World(db_session, "unproven")
        _mk_admission(
            db_session, world.student, world.other_offering, actor=world.manager
        )
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_PROGRAM_UNPROVEN"

    def test_published_examination_is_refused(self, db_session):
        world = _World(db_session, "published")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
            published=True,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_EXAM_PUBLISHED"

    def test_cancelled_examination_is_refused(self, db_session):
        world = _World(db_session, "cancelled")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
            cancelled=True,
        )
        db_session.commit()

        outcome = resolve_historical_eligibility(
            db_session,
            exam,
            world.student,
            _authorization(exam, creator=world.manager, approver=world.admin),
        )
        assert outcome.code == "HIST_EXAM_CANCELLED"


class TestApprovedWrite:
    def _ready_world(self, db_session, tag: str):
        world = _World(db_session, tag)
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
            tag=tag,
        )
        db_session.commit()
        return world, exam

    def test_historical_result_is_written_and_audited(self, db_session):
        world, exam = self._ready_world(db_session, "write")
        authorization = _authorization(
            exam, creator=world.manager, approver=world.admin
        )

        result = record_historical_result(
            db_session,
            exam.id,
            ResultCreate(student_id=world.student.id, score=81),
            world.manager,
            authorization=authorization,
        )

        assert result["result"]["score"] == 81.0
        assert db_session.query(ExaminationResult).count() == 1

        entry = (
            db_session.query(AuditLog)
            .filter(
                AuditLog.action == "examination.result.recorded",
                AuditLog.actor_id == world.manager.id,
            )
            .one()
        )
        assert entry.context["migration_source_sha256"] == SHA_A
        assert entry.context["migration_preview_sha256"] == SHA_B
        assert entry.context["migration_approver_id"] == str(world.admin.id)
        assert entry.context["migration_source_reference"] == "REG-2025-FALL-001"

    def test_self_approval_is_refused(self, db_session):
        world, exam = self._ready_world(db_session, "self")
        authorization = _authorization(
            exam, creator=world.manager, approver=world.manager
        )

        with pytest.raises(ExaminationError) as exc:
            record_historical_result(
                db_session,
                exam.id,
                ResultCreate(student_id=world.student.id, score=70),
                world.manager,
                authorization=authorization,
            )
        assert exc.value.code == "HIST_MIGRATION_SELF_APPROVED"

    def test_invalid_checksum_is_refused(self, db_session):
        world, exam = self._ready_world(db_session, "checksum")
        authorization = _authorization(
            exam,
            creator=world.manager,
            approver=world.admin,
            source_sha256="not-a-digest",
        )

        with pytest.raises(ExaminationError) as exc:
            record_historical_result(
                db_session,
                exam.id,
                ResultCreate(student_id=world.student.id, score=70),
                world.manager,
                authorization=authorization,
            )
        assert exc.value.code == "HIST_MIGRATION_CHECKSUM_INVALID"

    def test_applier_must_be_the_creator(self, db_session):
        world, exam = self._ready_world(db_session, "applier")
        authorization = _authorization(
            exam, creator=world.manager, approver=world.admin
        )

        with pytest.raises(ExaminationError) as exc:
            record_historical_result(
                db_session,
                exam.id,
                ResultCreate(student_id=world.student.id, score=70),
                world.admin,
                authorization=authorization,
            )
        assert exc.value.code == "HIST_MIGRATION_APPLIER_MISMATCH"

    def test_teacher_is_refused_by_the_service(self, db_session):
        world, exam = self._ready_world(db_session, "teacher")
        teacher = _mk_user(db_session, role_name="TEACHER", tag="teacher")
        db_session.commit()
        authorization = _authorization(
            exam, creator=teacher, approver=world.admin
        )

        with pytest.raises(ExaminationError) as exc:
            record_historical_result(
                db_session,
                exam.id,
                ResultCreate(student_id=world.student.id, score=70),
                teacher,
                authorization=authorization,
            )
        assert exc.value.code == "EXAM_FORBIDDEN"

    def test_score_above_maximum_is_refused(self, db_session):
        world = _World(db_session, "max")
        _mk_admission(db_session, world.student, world.offering, actor=world.manager)
        exam = _mk_exam(
            db_session,
            world.course,
            world.period,
            world.section,
            world.manager,
            offering=world.offering,
            max_score=50,
            tag="max",
        )
        db_session.commit()

        with pytest.raises(ExaminationError) as exc:
            record_historical_result(
                db_session,
                exam.id,
                ResultCreate(student_id=world.student.id, score=75),
                world.manager,
                authorization=_authorization(
                    exam, creator=world.manager, approver=world.admin
                ),
            )
        assert exc.value.code == "EXAM_SCORE_ABOVE_MAXIMUM"

    def test_duplicate_result_is_refused(self, db_session):
        world, exam = self._ready_world(db_session, "duplicate")
        authorization = _authorization(
            exam, creator=world.manager, approver=world.admin
        )
        record_historical_result(
            db_session,
            exam.id,
            ResultCreate(student_id=world.student.id, score=70),
            world.manager,
            authorization=authorization,
        )

        with pytest.raises(ExaminationError) as exc:
            record_historical_result(
                db_session,
                exam.id,
                ResultCreate(student_id=world.student.id, score=71),
                world.manager,
                authorization=authorization,
            )
        assert exc.value.code == "EXAM_RESULT_ALREADY_RECORDED"
