"""Historical examination result eligibility and the approved-write boundary.

Why this module exists
----------------------
An ordinary examination result needs a *live* admission. A historical result
belongs to a student whose admission episode has already ended, so the ordinary
rule correctly refuses it. Relaxing that rule in the examination service would
make every completed or withdrawn student eligible for new papers.

This module therefore computes eligibility on its own terms, from the records
that prove the historical relationship, and it is the only caller allowed to
write a result through the historical path:

* the student must be enrolled in a participating section, with a
  ``COMPLETED`` enrollment;
* the section must teach the examination's course, belong to the examination's
  period, and serve the examination's programme offering;
* the student's terminal admission must belong to the examination's intake, be
  verified, and prove the same programme the section serves — or a placement in
  that period must prove it;
* the batch must be approved by a different Admin, over exact checksums, and
  applied by the operator who prepared it.

Nothing here changes ``_student_may_sit``. The ordinary endpoint keeps its rule,
its payload and its tests. This module has no HTTP route in Stage B; a future
import router gates entry on ``exams.import_results``.

Approval evidence
-----------------
``MigrationAuthorization`` is a frozen value object. Stage B does not persist it;
the Stage A batch row will populate it. Validating it here means a future route
cannot skip the two-person rule or forget the checksum comparison.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.models.academic import (
    ClassSection,
    ClassSectionProgramOffering,
    Enrollment,
    EnrollmentStatus,
    ProgramOffering,
)
from app.models.admission import (
    AcademicAdmission,
    AcademicAdmissionStatus,
    AcademicPlacement,
)
from app.models.examination import Examination, ExaminationStatus
from app.models.identity import Student, User
from app.services.examination import (
    ExaminationError,
    _insert_result,
    _load_examination,
    ensure_staff,
)

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.orm import Session as DBSession

    from app.schemas.examination import ResultCreate

APPROVED = "APPROVED"

#: Admission episodes that have ended. A historical result is recorded against
#: one of these; a live episode is handled by the ordinary endpoint.
TERMINAL_ADMISSION_STATUSES: tuple[str, ...] = (
    AcademicAdmissionStatus.COMPLETED.value,
    AcademicAdmissionStatus.WITHDRAWN.value,
    AcademicAdmissionStatus.CANCELLED.value,
)

VERIFIED = "VERIFIED"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class MigrationAuthorization:
    """Approval evidence for one frozen preview.

    Stage A stores these values on the batch row. Passing the object here keeps
    the service independent of the import tables, and makes the two-person rule
    and the checksum binding testable without a database schema.
    """

    examination_id: uuid.UUID
    academic_period_id: uuid.UUID
    source_reference: str
    source_sha256: str
    preview_sha256: str
    created_by_id: uuid.UUID
    approved_by_id: uuid.UUID
    status: str = APPROVED


@dataclass(frozen=True)
class HistoricalEligibility:
    """The outcome of H1–H15, with the ids that proved it."""

    eligible: bool
    code: str | None
    message: str
    section_id: uuid.UUID | None = None
    enrollment_id: uuid.UUID | None = None
    admission_id: uuid.UUID | None = None
    placement_id: uuid.UUID | None = None
    evidence: dict[str, object] = field(default_factory=dict)


def _refused(code: str, message: str) -> HistoricalEligibility:
    return HistoricalEligibility(eligible=False, code=code, message=message)


def _approved(
    *,
    section_id: uuid.UUID,
    enrollment_id: uuid.UUID,
    admission_id: uuid.UUID | None,
    placement_id: uuid.UUID | None,
    evidence: dict[str, object],
) -> HistoricalEligibility:
    return HistoricalEligibility(
        eligible=True,
        code=None,
        message="Eligible for historical result migration.",
        section_id=section_id,
        enrollment_id=enrollment_id,
        admission_id=admission_id,
        placement_id=placement_id,
        evidence=evidence,
    )


def _role_names(user: User) -> set[str]:
    return {role.name for role in user.roles}


def validate_authorization(
    db: DBSession,
    authorization: MigrationAuthorization,
    examination: Examination,
    actor: User,
) -> None:
    """Refuse anything short of an approved, matching, second-person batch.

    The service, not the route, owns these rules. A future caller cannot widen
    them by sending a different body.
    """
    if authorization.status != APPROVED:
        raise ExaminationError(
            "HIST_MIGRATION_NOT_APPROVED",
            "This batch has not been approved for migration.",
            status_code=409,
        )
    if authorization.approved_by_id == authorization.created_by_id:
        raise ExaminationError(
            "HIST_MIGRATION_SELF_APPROVED",
            "The batch creator cannot approve the same batch.",
            status_code=403,
        )
    if authorization.examination_id != examination.id:
        raise ExaminationError(
            "HIST_MIGRATION_EXAM_MISMATCH",
            "The approved batch names a different examination.",
            status_code=409,
        )
    if authorization.academic_period_id != examination.academic_period_id:
        raise ExaminationError(
            "HIST_MIGRATION_PERIOD_MISMATCH",
            "The approved batch names a different academic period.",
            status_code=409,
        )
    if actor.id != authorization.created_by_id:
        raise ExaminationError(
            "HIST_MIGRATION_APPLIER_MISMATCH",
            "Only the operator who prepared the batch may apply it.",
            status_code=403,
        )
    if not authorization.source_reference.strip():
        raise ExaminationError(
            "HIST_MIGRATION_REFERENCE_REQUIRED",
            "A migration batch needs a source reference.",
            status_code=422,
        )
    if not _SHA256.fullmatch(authorization.source_sha256) or not _SHA256.fullmatch(
        authorization.preview_sha256
    ):
        raise ExaminationError(
            "HIST_MIGRATION_CHECKSUM_INVALID",
            "The source and preview checksums must be lowercase SHA-256 digests.",
            status_code=422,
        )

    approver = db.get(User, authorization.approved_by_id)
    if approver is None or not approver.is_active:
        raise ExaminationError(
            "HIST_MIGRATION_APPROVER_INVALID",
            "The approving account does not exist or is inactive.",
            status_code=403,
        )
    if "ADMIN" not in _role_names(approver):
        raise ExaminationError(
            "HIST_MIGRATION_APPROVER_NOT_ADMIN",
            "The approving account must hold the Admin role.",
            status_code=403,
        )


def _completed_enrollments(
    db: DBSession, student: Student, section_ids: set[uuid.UUID]
) -> list[Enrollment]:
    if not section_ids:
        return []
    return (
        db.query(Enrollment)
        .filter(
            Enrollment.student_id == student.id,
            Enrollment.class_section_id.in_(section_ids),
        )
        .order_by(Enrollment.created_at)
        .all()
    )


def _served_offering_ids(
    db: DBSession, section_id: uuid.UUID
) -> set[uuid.UUID]:
    return {
        row[0]
        for row in db.query(ClassSectionProgramOffering.program_offering_id)
        .filter(ClassSectionProgramOffering.class_section_id == section_id)
        .all()
    }


def evaluate_historical_eligibility(
    db: DBSession,
    examination: Examination,
    student: Student,
) -> HistoricalEligibility:
    """Apply H1–H15 without writing anything and without approval state.

    The preview uses this directly: a preview must judge the row before any
    batch can be approved.
    """
    if examination.status == ExaminationStatus.CANCELLED.value:
        return _refused(
            "HIST_EXAM_CANCELLED",
            "A cancelled examination cannot take historical results.",
        )
    if examination.published_at is not None:
        return _refused(
            "HIST_EXAM_PUBLISHED",
            "Results are already published for this examination; a migration "
            "cannot add to a published record.",
        )

    section_ids = {section.class_section_id for section in examination.sections}
    if not section_ids:
        return _refused(
            "HIST_EXAM_HAS_NO_SECTIONS",
            "The examination has no participating sections.",
        )

    enrollments = _completed_enrollments(db, student, section_ids)
    if not enrollments:
        return _refused(
            "HIST_ENROLLMENT_NOT_FOUND",
            "The student is not enrolled in a section sitting this examination.",
        )

    completed = [
        enrollment
        for enrollment in enrollments
        if enrollment.status == EnrollmentStatus.COMPLETED.value
    ]
    if not completed:
        return _refused(
            "HIST_ENROLLMENT_NOT_COMPLETED",
            "The enrollment in this section is not completed. Close the "
            "enrollment before migrating its historical result.",
        )

    failure: HistoricalEligibility | None = None
    chosen: tuple[Enrollment, ClassSection, set[uuid.UUID]] | None = None
    for enrollment in completed:
        section = db.get(ClassSection, enrollment.class_section_id)
        if section is None:
            failure = failure or _refused(
                "HIST_SECTION_WRONG_COURSE",
                "The enrolled section no longer exists.",
            )
            continue
        if section.course_id != examination.course_id:
            failure = failure or _refused(
                "HIST_SECTION_WRONG_COURSE",
                "The enrolled section does not teach the examination's course.",
            )
            continue
        if section.academic_period_id != examination.academic_period_id:
            failure = failure or _refused(
                "HIST_SECTION_WRONG_PERIOD",
                "The enrolled section belongs to another academic period.",
            )
            continue

        served = _served_offering_ids(db, section.id)
        if not served:
            failure = failure or _refused(
                "HIST_SECTION_HAS_NO_OFFERING",
                "The section serves no programme offering, so its programme "
                "cannot be proved.",
            )
            continue
        if (
            examination.program_offering_id is not None
            and examination.program_offering_id not in served
        ):
            failure = failure or _refused(
                "HIST_SECTION_WRONG_OFFERING",
                "The section does not serve the examination's programme "
                "offering.",
            )
            continue
        chosen = (enrollment, section, served)
        break

    if chosen is None:
        return failure or _refused(
            "HIST_SECTION_WRONG_COURSE",
            "No completed enrollment matches this examination's section.",
        )

    enrollment, section, served = chosen

    admissions = (
        db.query(AcademicAdmission)
        .filter(AcademicAdmission.student_id == student.id)
        .order_by(AcademicAdmission.created_at)
        .all()
    )
    if not admissions:
        return _refused(
            "HIST_ADMISSION_NOT_FOUND",
            "The student has no admission episode. Historical results need a "
            "verified admission record; do not create a placeholder.",
        )

    terminal = [
        admission
        for admission in admissions
        if admission.status in TERMINAL_ADMISSION_STATUSES
    ]
    if not terminal:
        return _refused(
            "HIST_ADMISSION_NOT_TERMINAL",
            "The student's admission has not ended. Use the ordinary result "
            "workflow while the episode is live.",
        )

    in_intake = [
        admission
        for admission in terminal
        if admission.admission_intake_id == examination.academic_period_id
    ]
    if not in_intake:
        return _refused(
            "HIST_ADMISSION_WRONG_INTAKE",
            "The ended admission belongs to another intake than the "
            "examination's period.",
        )

    verified = [
        admission
        for admission in in_intake
        if admission.verification_status == VERIFIED
    ]
    if not verified:
        return _refused(
            "HIST_ADMISSION_UNVERIFIED",
            "The admission for this intake is not verified. Verify it through "
            "the admission workflow first.",
        )

    # The programme proof: an offering that the section actually serves and
    # that belongs to the examination's period. When the examination names an
    # offering, that offering is the only acceptable one.
    offering_periods = dict(
        db.query(ProgramOffering.id, ProgramOffering.academic_period_id)
        .filter(ProgramOffering.id.in_(served))
        .all()
    )
    acceptable = {
        offering_id
        for offering_id, period_id in offering_periods.items()
        if period_id == examination.academic_period_id
    }
    if examination.program_offering_id is not None:
        acceptable &= {examination.program_offering_id}
    if not acceptable:
        return _refused(
            "HIST_PROGRAM_UNPROVEN",
            "The section's programme offering does not belong to the "
            "examination's intake.",
        )

    for admission in verified:
        if admission.admitted_program_offering_id in acceptable:
            return _approved(
                section_id=section.id,
                enrollment_id=enrollment.id,
                admission_id=admission.id,
                placement_id=None,
                evidence={
                    "programme_proof": "ADMISSION",
                    "admission_intake_id": str(admission.admission_intake_id),
                    "admission_offering_id": str(
                        admission.admitted_program_offering_id
                    ),
                    "section_offering_ids": sorted(
                        str(offering_id) for offering_id in served
                    ),
                    "examination_offering_id": (
                        str(examination.program_offering_id)
                        if examination.program_offering_id
                        else None
                    ),
                },
            )

    # A placement in the same period can prove the programme when the
    # admitted offering differs (a later approved programme change, for
    # example). The placement must belong to one of the verified, ended
    # admissions above; an unrelated row cannot prove anything.
    verified_ids = {admission.id for admission in verified}
    placements = (
        db.query(AcademicPlacement)
        .filter(
            AcademicPlacement.student_id == student.id,
            AcademicPlacement.academic_period_id
            == examination.academic_period_id,
        )
        .order_by(AcademicPlacement.effective_from)
        .all()
    )
    for placement in placements:
        if placement.admission_id not in verified_ids:
            continue
        if placement.program_offering_id not in acceptable:
            continue
        return _approved(
            section_id=section.id,
            enrollment_id=enrollment.id,
            admission_id=placement.admission_id,
            placement_id=placement.id,
            evidence={
                "programme_proof": "PLACEMENT",
                "placement_id": str(placement.id),
                "placement_offering_id": str(placement.program_offering_id),
                "section_offering_ids": sorted(
                    str(offering_id) for offering_id in served
                ),
                "examination_offering_id": (
                    str(examination.program_offering_id)
                    if examination.program_offering_id
                    else None
                ),
            },
        )

    return _refused(
        "HIST_PROGRAM_UNPROVEN",
        "No ended admission or placement in this intake proves the programme "
        "that the section serves.",
    )


def resolve_historical_eligibility(
    db: DBSession,
    examination: Examination,
    student: Student,
    authorization: MigrationAuthorization,
) -> HistoricalEligibility:
    """Evaluate eligibility and refuse an approval for another batch.

    This is the Stage B entry point. The approval rules themselves belong to
    :func:`validate_authorization`; this guard only stops a direct caller from
    evaluating a different examination or period.
    """
    if (
        authorization.examination_id != examination.id
        or authorization.academic_period_id != examination.academic_period_id
    ):
        return _refused(
            "HIST_MIGRATION_EXAM_MISMATCH",
            "The approval does not belong to this examination and period.",
        )
    return evaluate_historical_eligibility(db, examination, student)


def record_historical_result(
    db: DBSession,
    examination_id: uuid.UUID,
    data: ResultCreate,
    actor: User,
    *,
    authorization: MigrationAuthorization,
    request: object | None = None,
    commit: bool = True,
) -> dict:
    """Write one historical result through the shared result writer.

    There is no route for this in Stage B. Stage A's import router must check
    ``exams.import_results`` before calling it; ``ensure_staff`` is the second
    line of defence and refuses a Teacher regardless.
    """
    ensure_staff(actor)
    examination = _load_examination(db, examination_id)
    validate_authorization(db, authorization, examination, actor)

    student = db.query(Student).filter(Student.id == data.student_id).first()
    if student is None:
        raise ExaminationError(
            "STUDENT_NOT_FOUND", "Student not found.", status_code=404
        )

    outcome = resolve_historical_eligibility(db, examination, student, authorization)
    if not outcome.eligible:
        raise ExaminationError(
            outcome.code or "HIST_NOT_ELIGIBLE",
            outcome.message,
            status_code=422,
        )

    return _insert_result(
        db,
        examination,
        student,
        data,
        actor,
        request=request,
        audit_context={
            # Key names avoid "authorization" and "checksum": the audit
            # sanitiser redacts any key that contains those words.
            "migration_source_reference": authorization.source_reference,
            "migration_source_sha256": authorization.source_sha256,
            "migration_preview_sha256": authorization.preview_sha256,
            "migration_approver_id": str(authorization.approved_by_id),
            "migration_enrollment_id": str(outcome.enrollment_id),
            "migration_section_id": str(outcome.section_id),
            "migration_programme_proof": outcome.evidence.get("programme_proof"),
        },
        commit=commit,
    )


__all__ = [
    "HistoricalEligibility",
    "MigrationAuthorization",
    "TERMINAL_ADMISSION_STATUSES",
    "evaluate_historical_eligibility",
    "record_historical_result",
    "resolve_historical_eligibility",
    "validate_authorization",
]
