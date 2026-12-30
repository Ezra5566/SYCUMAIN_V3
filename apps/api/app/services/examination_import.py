"""Historical examination-result import: preview, approval, apply, reversal.

The contract is deliberately small and strict:

* **One batch is one examination.** The examination already fixes the course,
  period, programme offering and participating sections, so the file carries
  only a student number and a result.
* **Preview writes staging rows, never results.** Every row is judged against
  the Stage B eligibility policy and reported. The operator sees the exact
  outcome before anything is approved.
* **Approval is a different Admin.** Both digests are restated and compared.
  The batch is frozen: a new file means a new batch.
* **Apply is one transaction.** Every result is written by the shared result
  writer, and a failure at any row rolls the whole batch back.
* **Reversal never deletes.** A reversed result keeps its score, recorder and
  audit history; it only stops counting as live.

This module does not compute a grade, derive a letter, or change the ordinary
examination endpoint.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

from app.audit import record_audit
from app.config.settings import get_settings
from app.models.academic import ClassSection
from app.models.examination import Examination, ExaminationResult
from app.models.examination_import import (
    ExaminationImportBatch,
    ExaminationImportRow,
    ExaminationImportStatus,
)
from app.models.identity import Student, User
from app.schemas.examination import ResultCreate
from app.services.examination import ExaminationError, _load_examination, ensure_staff
from app.services.examination_migration import (
    MigrationAuthorization,
    evaluate_historical_eligibility,
    record_historical_result,
    validate_authorization,
)

if TYPE_CHECKING:
    import uuid

    from sqlalchemy.orm import Session as DBSession

STATUS_VALID = "VALID"
STATUS_IMPORTED = "IMPORTED"
STATUS_SKIPPED = "SKIPPED"
STATUS_ERROR = "ERROR"

REQUIRED_COLUMNS: tuple[str, ...] = ("student_id", "score")
TEMPLATE_COLUMNS: tuple[str, ...] = (
    "student_id",
    "score",
    "letter_grade",
    "note",
    "section_code",
)
TEMPLATE_EXAMPLE: tuple[str, ...] = (
    "STU-2025-001",
    "81.5",
    "B",
    "Recorded from the 2025 Fall result register.",
    "A",
)

COLUMN_ALIASES: dict[str, str] = {
    "student number": "student_id",
    "student id": "student_id",
    "student no": "student_id",
    "studentno": "student_id",
    "matriculation": "student_id",
    "number": "student_id",
    "mark": "score",
    "result": "score",
    "grade": "letter_grade",
    "letter": "letter_grade",
    "notes": "note",
    "comment": "note",
    "section": "section_code",
}

MAX_LETTER_GRADE = 5
MAX_NOTE = 500


class ImportFileError(ValueError):
    """The upload is not a usable result file, or a batch rule was broken."""

    def __init__(self, code: str, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass
class ParsedRow:
    row_number: int
    student_number: str
    raw_score: str
    letter_grade: str | None
    note: str | None
    section_code: str | None
    parse_code: str | None = None
    parse_message: str | None = None
    score: Decimal | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _normalize_header(name: str) -> str:
    cleaned = " ".join(name.replace("_", " ").replace("-", " ").split()).lower()
    if cleaned in COLUMN_ALIASES:
        return COLUMN_ALIASES[cleaned]
    return cleaned.replace(" ", "_")


def build_template_csv() -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(TEMPLATE_COLUMNS)
    writer.writerow(TEMPLATE_EXAMPLE)
    return buffer.getvalue()


def parse_rows(raw: bytes, *, max_rows: int) -> list[ParsedRow]:
    """Read the file into rows without touching the database."""
    if not raw or not raw.strip():
        raise ImportFileError("IMPORT_FILE_EMPTY", "The uploaded file is empty.")

    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError(
            "IMPORT_FILE_NOT_UTF8", "The file must be UTF-8 encoded CSV."
        ) from exc

    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(text), dialect)
    try:
        header = next(reader)
    except StopIteration as exc:
        raise ImportFileError("IMPORT_FILE_EMPTY", "The file has no header row.") from exc

    canonical = [_normalize_header(cell) for cell in header]
    if len(set(canonical)) != len(canonical):
        raise ImportFileError(
            "IMPORT_DUPLICATE_COLUMN",
            "The header repeats a column. Each column may appear once.",
        )
    missing = [column for column in REQUIRED_COLUMNS if column not in canonical]
    if missing:
        raise ImportFileError(
            "IMPORT_MISSING_COLUMN",
            "The file is missing required column(s): " + ", ".join(missing) + ".",
        )

    index = {name: position for position, name in enumerate(canonical)}
    rows: list[ParsedRow] = []
    for line_number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(rows) >= max_rows:
            raise ImportFileError(
                "IMPORT_ROW_LIMIT",
                f"The file has more than the {max_rows} row limit.",
            )
        values = {
            name: (cells[position].strip() if position < len(cells) else "")
            for name, position in index.items()
        }
        row = ParsedRow(
            row_number=line_number,
            student_number=values.get("student_id", ""),
            raw_score=values.get("score", ""),
            letter_grade=(values.get("letter_grade") or "").strip() or None,
            note=(values.get("note") or "").strip() or None,
            section_code=(values.get("section_code") or "").strip() or None,
        )
        if not row.student_number:
            row.parse_code = "IMPORT_STUDENT_REQUIRED"
            row.parse_message = "The student number is empty."
        elif not row.raw_score:
            row.parse_code = "IMPORT_SCORE_REQUIRED"
            row.parse_message = "The score is empty."
        else:
            try:
                score = Decimal(row.raw_score)
            except InvalidOperation:
                row.parse_code = "IMPORT_SCORE_INVALID"
                row.parse_message = f"{row.raw_score!r} is not a number."
            else:
                if not score.is_finite() or score < 0:
                    row.parse_code = "IMPORT_SCORE_INVALID"
                    row.parse_message = "The score must be zero or greater."
                else:
                    row.score = score.quantize(Decimal("0.01"))
        if row.letter_grade and len(row.letter_grade) > MAX_LETTER_GRADE:
            row.parse_code = "IMPORT_LETTER_TOO_LONG"
            row.parse_message = (
                f"The letter grade is longer than {MAX_LETTER_GRADE} characters."
            )
        if row.note and len(row.note) > MAX_NOTE:
            row.parse_code = "IMPORT_NOTE_TOO_LONG"
            row.parse_message = f"The note is longer than {MAX_NOTE} characters."
        rows.append(row)

    if not rows:
        raise ImportFileError("IMPORT_NO_ROWS", "The file has no data rows.")
    return rows


def _preview_digest(rows: list[ParsedRow]) -> str:
    canonical = [
        {
            "row": row.row_number,
            "student_id": row.student_number,
            "score": str(row.score) if row.score is not None else row.raw_score,
            "letter_grade": row.letter_grade,
            "note": row.note,
            "section_code": row.section_code,
        }
        for row in rows
    ]
    encoded = json.dumps(
        canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _source_digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _live_result_exists(
    db: DBSession, examination_id: uuid.UUID, student_id: uuid.UUID
) -> bool:
    return (
        db.query(ExaminationResult.id)
        .filter(
            ExaminationResult.examination_id == examination_id,
            ExaminationResult.student_id == student_id,
            ExaminationResult.superseded_at.is_(None),
            ExaminationResult.reversed_at.is_(None),
        )
        .first()
        is not None
    )


def _validate_row(
    db: DBSession,
    examination: Examination,
    parsed: ParsedRow,
    seen_numbers: dict[str, int],
) -> ExaminationImportRow:
    row = ExaminationImportRow(
        batch_id=None,  # set by the caller after the batch has an id
        row_number=parsed.row_number,
        student_number=parsed.student_number[:50],
        score=parsed.score,
        letter_grade=parsed.letter_grade,
        note=parsed.note,
        status=STATUS_ERROR,
    )

    if parsed.parse_code:
        row.outcome_code = parsed.parse_code
        row.outcome_message = parsed.parse_message
        return row

    previous_line = seen_numbers.get(parsed.student_number)
    if previous_line is not None:
        row.outcome_code = "IMPORT_DUPLICATE_STUDENT"
        row.outcome_message = (
            f"The student appears more than once in this file "
            f"(first at row {previous_line})."
        )
        return row
    seen_numbers[parsed.student_number] = parsed.row_number

    students = (
        db.query(Student).filter(Student.student_id == parsed.student_number).all()
    )
    if not students:
        row.outcome_code = "IMPORT_STUDENT_NOT_FOUND"
        row.outcome_message = "No student has this student number."
        return row
    if len(students) > 1:
        row.outcome_code = "IMPORT_STUDENT_AMBIGUOUS"
        row.outcome_message = "More than one student has this student number."
        return row

    student = students[0]
    row.student_id = student.id

    eligibility = evaluate_historical_eligibility(db, examination, student)
    if not eligibility.eligible:
        row.outcome_code = eligibility.code
        row.outcome_message = eligibility.message
        return row

    if parsed.section_code:
        section = db.get(ClassSection, eligibility.section_id)
        if section is None or (
            (section.section_code or "").strip().lower()
            != parsed.section_code.strip().lower()
        ):
            row.outcome_code = "IMPORT_SECTION_MISMATCH"
            row.outcome_message = (
                "The section code does not match the student's completed "
                "enrollment."
            )
            return row

    if parsed.score is None:
        row.outcome_code = "IMPORT_SCORE_INVALID"
        row.outcome_message = "The score could not be read."
        return row

    if examination.max_score is not None and parsed.score > examination.max_score:
        row.outcome_code = "EXAM_SCORE_ABOVE_MAXIMUM"
        row.outcome_message = (
            "The score exceeds the examination's stated maximum of "
            f"{float(examination.max_score):g}."
        )
        return row

    if _live_result_exists(db, examination.id, student.id):
        row.status = STATUS_SKIPPED
        row.outcome_code = "EXAM_RESULT_ALREADY_RECORDED"
        row.outcome_message = (
            "A live result already exists for this student. It was not changed."
        )
        return row

    row.status = STATUS_VALID
    row.outcome_code = None
    row.outcome_message = None
    return row


def _counts(rows: list[ExaminationImportRow]) -> dict:
    return {
        "total": len(rows),
        "valid": len([row for row in rows if row.status == STATUS_VALID]),
        "imported": len([row for row in rows if row.status == STATUS_IMPORTED]),
        "skipped": len([row for row in rows if row.status == STATUS_SKIPPED]),
        "failed": len([row for row in rows if row.status == STATUS_ERROR]),
    }


def batch_report(batch: ExaminationImportBatch) -> dict:
    counts = _counts(batch.rows)
    return {
        "id": batch.id,
        "examination_id": batch.examination_id,
        "academic_period_id": batch.academic_period_id,
        "source_name": batch.source_name,
        "source_reference": batch.source_reference,
        "source_sha256": batch.source_sha256,
        "preview_sha256": batch.preview_sha256,
        "status": batch.status,
        "created_by_id": batch.created_by_id,
        "approved_by_id": batch.approved_by_id,
        "approved_at": batch.approved_at,
        "approval_reference": batch.approval_reference,
        "applied_at": batch.applied_at,
        "reversed_at": batch.reversed_at,
        "reversal_reason": batch.reversal_reason,
        "created_at": batch.created_at,
        **counts,
        "rows": [
            {
                "row_number": row.row_number,
                "student_number": row.student_number,
                "student_id": row.student_id,
                "score": float(row.score) if row.score is not None else None,
                "letter_grade": row.letter_grade,
                "note": row.note,
                "status": row.status,
                "outcome_code": row.outcome_code,
                "outcome_message": row.outcome_message,
                "result_id": row.result_id,
            }
            for row in batch.rows
        ],
    }


def preview_import(
    db: DBSession,
    *,
    examination_id: uuid.UUID,
    source_name: str,
    source_reference: str,
    raw: bytes,
    actor: User,
    request: object | None = None,
) -> ExaminationImportBatch:
    """Parse and validate a file, writing staging rows only."""
    ensure_staff(actor)
    examination = _load_examination(db, examination_id)
    if examination.status == "CANCELLED":
        raise ImportFileError(
            "IMPORT_EXAM_CANCELLED",
            "A cancelled examination cannot take a migration batch.",
        )
    if examination.published_at is not None:
        raise ImportFileError(
            "IMPORT_EXAM_PUBLISHED",
            "Results are already published. A migration cannot add to a "
            "published record.",
        )

    settings = get_settings()
    parsed = parse_rows(raw, max_rows=settings.MAX_IMPORT_ROWS)

    batch = ExaminationImportBatch(
        examination_id=examination.id,
        academic_period_id=examination.academic_period_id,
        source_name=source_name[:255],
        source_reference=source_reference.strip()[:200],
        source_sha256=_source_digest(raw),
        preview_sha256=_preview_digest(parsed),
        status=ExaminationImportStatus.READY.value,
        counts_json={},
        created_by_id=actor.id,
    )
    db.add(batch)
    db.flush()

    seen: dict[str, int] = {}
    for parsed_row in parsed:
        row = _validate_row(db, examination, parsed_row, seen)
        row.batch_id = batch.id
        db.add(row)
    db.flush()

    batch.counts_json = _counts(batch.rows)
    record_audit(
        db,
        action="examination.import.previewed",
        actor=actor,
        entity_type="examination_import_batch",
        entity_id=batch.id,
        context={
            "examination_id": examination.id,
            "source_name": batch.source_name,
            "source_reference": batch.source_reference,
            "source_sha256": batch.source_sha256,
            "preview_sha256": batch.preview_sha256,
            "rows": batch.counts_json["total"],
            "failed": batch.counts_json["failed"],
        },
        request=request,
    )
    db.commit()
    db.refresh(batch)
    return batch


def _lock_batch(db: DBSession, batch_id: uuid.UUID) -> ExaminationImportBatch:
    batch = (
        db.query(ExaminationImportBatch)
        .filter(ExaminationImportBatch.id == batch_id)
        .with_for_update()
        .first()
    )
    if batch is None:
        raise ImportFileError(
            "IMPORT_BATCH_NOT_FOUND", "Import batch not found.", status_code=404
        )
    return batch


def approve_batch(
    db: DBSession,
    batch_id: uuid.UUID,
    *,
    source_sha256: str,
    preview_sha256: str,
    approval_reference: str,
    actor: User,
    request: object | None = None,
) -> ExaminationImportBatch:
    """Approve the exact frozen preview. The approver is a different Admin."""
    ensure_staff(actor)
    if "ADMIN" not in {role.name for role in actor.roles}:
        raise ImportFileError(
            "IMPORT_APPROVER_NOT_ADMIN",
            "Only an Admin may approve a historical result batch.",
            status_code=403,
        )

    batch = _lock_batch(db, batch_id)
    if batch.status != ExaminationImportStatus.READY.value:
        raise ImportFileError(
            "IMPORT_BATCH_NOT_READY",
            f"This batch is {batch.status.lower()} and cannot be approved.",
            status_code=409,
        )
    if actor.id == batch.created_by_id:
        raise ImportFileError(
            "IMPORT_SELF_APPROVAL",
            "The batch creator cannot approve the same batch.",
            status_code=403,
        )
    if (
        source_sha256 != batch.source_sha256
        or preview_sha256 != batch.preview_sha256
    ):
        raise ImportFileError(
            "IMPORT_DIGEST_MISMATCH",
            "The approved digests do not match the frozen preview.",
            status_code=409,
        )

    batch.status = ExaminationImportStatus.APPROVED.value
    batch.approved_by_id = actor.id
    batch.approved_at = _now()
    batch.approval_reference = approval_reference.strip()
    record_audit(
        db,
        action="examination.import.approved",
        actor=actor,
        entity_type="examination_import_batch",
        entity_id=batch.id,
        context={
            "examination_id": batch.examination_id,
            "source_sha256": batch.source_sha256,
            "preview_sha256": batch.preview_sha256,
            "approval_reference": batch.approval_reference,
        },
        request=request,
    )
    db.commit()
    db.refresh(batch)
    return batch


def _authorization(batch: ExaminationImportBatch) -> MigrationAuthorization:
    return MigrationAuthorization(
        examination_id=batch.examination_id,
        academic_period_id=batch.academic_period_id,
        source_reference=batch.source_reference,
        source_sha256=batch.source_sha256,
        preview_sha256=batch.preview_sha256,
        created_by_id=batch.created_by_id,
        approved_by_id=batch.approved_by_id,
        status=batch.status,
    )


def apply_batch(
    db: DBSession,
    batch_id: uuid.UUID,
    actor: User,
    *,
    skip_invalid: bool,
    request: object | None = None,
) -> ExaminationImportBatch:
    """Apply every valid row in one transaction.

    The batch row is locked first, so two simultaneous applies cannot both pass
    the status check. A failure at any row rolls back the whole batch; no
    partially imported cohort can exist.
    """
    ensure_staff(actor)
    batch = _lock_batch(db, batch_id)
    if batch.status != ExaminationImportStatus.APPROVED.value:
        raise ImportFileError(
            "IMPORT_NOT_APPROVED",
            f"This batch is {batch.status.lower()}; only an approved batch can "
            "be applied.",
            status_code=409,
        )

    examination = _load_examination(db, batch.examination_id)
    if examination.published_at is not None:
        raise ImportFileError(
            "IMPORT_EXAM_PUBLISHED",
            "The examination is already published and cannot take a batch.",
        )

    authorization = _authorization(batch)
    validate_authorization(db, authorization, examination, actor)

    failed = [row for row in batch.rows if row.status == STATUS_ERROR]
    if failed and not skip_invalid:
        raise ImportFileError(
            "IMPORT_HAS_ERROR_ROWS",
            f"{len(failed)} row(s) are invalid. Fix the file or apply only the "
            "valid rows explicitly.",
        )

    candidates = [row for row in batch.rows if row.status == STATUS_VALID]
    if not candidates:
        raise ImportFileError(
            "IMPORT_NO_VALID_ROWS", "This batch has no valid row to apply."
        )

    try:
        for row in candidates:
            if row.student_id is None or row.score is None:
                raise ImportFileError(
                    "IMPORT_ROW_INCOMPLETE",
                    f"Row {row.row_number} is not complete.",
                )
            written = record_historical_result(
                db,
                examination.id,
                ResultCreate(
                    student_id=row.student_id,
                    score=float(row.score),
                    letter_grade=row.letter_grade,
                    note=row.note,
                ),
                actor,
                authorization=authorization,
                request=request,
                commit=False,
            )
            row.result_id = written["result"]["id"]
            row.status = STATUS_IMPORTED

        batch.status = ExaminationImportStatus.APPLIED.value
        batch.applied_at = _now()
        batch.finished_at = _now()
        batch.counts_json = _counts(batch.rows)
        record_audit(
            db,
            action="examination.import.applied",
            actor=actor,
            entity_type="examination_import_batch",
            entity_id=batch.id,
            context={
                "examination_id": batch.examination_id,
                "source_sha256": batch.source_sha256,
                "preview_sha256": batch.preview_sha256,
                "imported": batch.counts_json["imported"],
                "skipped": batch.counts_json["skipped"],
            },
            request=request,
        )
        db.commit()
    except ExaminationError as exc:
        db.rollback()
        raise ImportFileError(
            exc.code, str(exc), status_code=exc.status_code
        ) from exc
    except ImportFileError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(batch)
    return batch


def reverse_batch(
    db: DBSession,
    batch_id: uuid.UUID,
    *,
    reason: str,
    confirm_sha256: str,
    actor: User,
    request: object | None = None,
) -> ExaminationImportBatch:
    """Mark the batch's results reversed. Rows and audit history stay."""
    ensure_staff(actor)
    if len(reason.strip()) < 10:
        raise ImportFileError(
            "IMPORT_REVERSAL_REASON_REQUIRED",
            "A reversal needs a reason of at least 10 characters.",
        )
    batch = _lock_batch(db, batch_id)
    if batch.status != ExaminationImportStatus.APPLIED.value:
        raise ImportFileError(
            "IMPORT_BATCH_NOT_APPLIED",
            f"This batch is {batch.status.lower()} and cannot be reversed.",
            status_code=409,
        )
    if confirm_sha256 != batch.source_sha256:
        raise ImportFileError(
            "IMPORT_DIGEST_MISMATCH",
            "The confirmed digest does not match the applied batch.",
            status_code=409,
        )

    examination = _load_examination(db, batch.examination_id)
    if examination.published_at is not None:
        raise ImportFileError(
            "IMPORT_EXAM_PUBLISHED",
            "Published results cannot be reversed. Use the correction workflow.",
            status_code=409,
        )

    result_ids = [row.result_id for row in batch.rows if row.result_id is not None]
    if not result_ids:
        raise ImportFileError(
            "IMPORT_NO_RESULTS", "This batch created no result to reverse."
        )

    results = (
        db.query(ExaminationResult)
        .filter(ExaminationResult.id.in_(result_ids))
        .with_for_update()
        .all()
    )
    if len(results) != len(result_ids):
        raise ImportFileError(
            "IMPORT_RESULT_MISSING",
            "A result created by this batch no longer exists. Refusing a "
            "partial reversal.",
            status_code=409,
        )
    corrected = [row for row in results if row.superseded_at is not None]
    if corrected:
        raise ImportFileError(
            "IMPORT_RESULT_CORRECTED",
            "A corrected result cannot be reversed. Use a further correction.",
            status_code=409,
        )
    already = [row for row in results if row.reversed_at is not None]
    if already:
        raise ImportFileError(
            "IMPORT_RESULT_ALREADY_REVERSED",
            "A result in this batch is already reversed.",
            status_code=409,
        )

    now = _now()
    for result in results:
        result.reversed_at = now
        result.reversed_by_id = actor.id
        result.reversal_reason = reason.strip()
        record_audit(
            db,
            action="examination.result.reversed",
            actor=actor,
            entity_type="examination_result",
            entity_id=result.id,
            context={
                "examination_id": batch.examination_id,
                "import_batch_id": batch.id,
                "reason": reason.strip(),
            },
            request=request,
        )

    batch.status = ExaminationImportStatus.REVERSED.value
    batch.reversed_at = now
    batch.reversed_by_id = actor.id
    batch.reversal_reason = reason.strip()
    batch.finished_at = now
    record_audit(
        db,
        action="examination.import.reversed",
        actor=actor,
        entity_type="examination_import_batch",
        entity_id=batch.id,
        context={
            "examination_id": batch.examination_id,
            "results": len(results),
            "reason": reason.strip(),
        },
        request=request,
    )
    db.commit()
    db.refresh(batch)
    return batch


def get_batch(db: DBSession, batch_id: uuid.UUID) -> ExaminationImportBatch:
    batch = db.get(ExaminationImportBatch, batch_id)
    if batch is None:
        raise ImportFileError(
            "IMPORT_BATCH_NOT_FOUND", "Import batch not found.", status_code=404
        )
    return batch


def list_batches(
    db: DBSession, *, examination_id: uuid.UUID | None = None, limit: int = 100
) -> list[ExaminationImportBatch]:
    query = db.query(ExaminationImportBatch).order_by(
        ExaminationImportBatch.created_at.desc()
    )
    if examination_id is not None:
        query = query.filter(
            ExaminationImportBatch.examination_id == examination_id
        )
    return query.limit(limit).all()


__all__ = [
    "ImportFileError",
    "apply_batch",
    "approve_batch",
    "batch_report",
    "build_template_csv",
    "get_batch",
    "list_batches",
    "parse_rows",
    "preview_import",
    "reverse_batch",
]
