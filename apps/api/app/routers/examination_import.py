"""Historical examination-result import endpoints.

Seven routes, all behind dedicated permissions:

* prepare and read batches — ``exams.import_results``
* approve a frozen batch — ``exams.approve_result_import`` (Admin only)
* apply and reverse — ``exams.import_results``

The router is mounted before ``/examinations`` and uses a distinct prefix, so
``/{examination_id}`` cannot capture ``/examination-imports``.
"""

from __future__ import annotations

import uuid  # noqa: TC003 - FastAPI resolves UUID annotations at runtime
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi import status as http_status
from fastapi.responses import Response
from sqlalchemy.orm import Session as DBSession  # noqa: TC002

from app.auth.dependencies import get_db
from app.config.settings import get_settings
from app.models.identity import User  # noqa: TC001 - FastAPI dependency
from app.permissions.checks import require_permission
from app.schemas.examination_import import (
    ExaminationImportApproval,
    ExaminationImportList,
    ExaminationImportReport,
    ExaminationImportReversal,
)
from app.services import examination_import as svc

router = APIRouter(prefix="/examination-imports", tags=["examination-imports"])

_IMPORT = "exams.import_results"
_APPROVE = "exams.approve_result_import"


def _http_error(exc: svc.ImportFileError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"error": {"code": exc.code, "message": exc.message}},
    )


def _read_upload(file: UploadFile) -> bytes:
    settings = get_settings()
    limit = settings.MAX_IMPORT_SIZE_MB * 1024 * 1024
    raw = file.file.read(limit + 1)
    if len(raw) > limit:
        raise HTTPException(
            status_code=http_status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail={
                "error": {
                    "code": "IMPORT_TOO_LARGE",
                    "message": f"The file is larger than {settings.MAX_IMPORT_SIZE_MB} MB.",
                }
            },
        )
    return raw


@router.get("/template")
def import_template(
    current_user: User = Depends(require_permission(_IMPORT)),
) -> Response:
    """Download the CSV header and one example row."""
    return Response(
        content=svc.build_template_csv(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="exam-results-template.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/preview", response_model=ExaminationImportReport)
def preview(
    request: Request,
    file: Annotated[UploadFile, File()],
    examination_id: Annotated[uuid.UUID, Query()],
    source_reference: Annotated[str, Query(min_length=1, max_length=200)],
    current_user: User = Depends(require_permission(_IMPORT)),
    db: DBSession = Depends(get_db),
) -> ExaminationImportReport:
    """Validate a file and stage the batch. No result is written."""
    try:
        batch = svc.preview_import(
            db,
            examination_id=examination_id,
            source_name=file.filename or "results.csv",
            source_reference=source_reference,
            raw=_read_upload(file),
            actor=current_user,
            request=request,
        )
    except svc.ImportFileError as exc:
        raise _http_error(exc) from None
    return ExaminationImportReport(**svc.batch_report(batch))


@router.get("", response_model=ExaminationImportList)
def list_batches(
    examination_id: Annotated[uuid.UUID | None, Query()] = None,
    current_user: User = Depends(require_permission(_IMPORT)),
    db: DBSession = Depends(get_db),
) -> ExaminationImportList:
    batches = svc.list_batches(db, examination_id=examination_id)
    items = [svc.batch_report(batch) for batch in batches]
    return ExaminationImportList(items=items, total=len(items))


@router.get("/{batch_id}", response_model=ExaminationImportReport)
def get_batch(
    batch_id: uuid.UUID,
    current_user: User = Depends(require_permission(_IMPORT)),
    db: DBSession = Depends(get_db),
) -> ExaminationImportReport:
    try:
        batch = svc.get_batch(db, batch_id)
    except svc.ImportFileError as exc:
        raise _http_error(exc) from None
    return ExaminationImportReport(**svc.batch_report(batch))


@router.post("/{batch_id}/approval", response_model=ExaminationImportReport)
def approve(
    batch_id: uuid.UUID,
    data: ExaminationImportApproval,
    request: Request,
    current_user: User = Depends(require_permission(_APPROVE)),
    db: DBSession = Depends(get_db),
) -> ExaminationImportReport:
    try:
        batch = svc.approve_batch(
            db,
            batch_id,
            source_sha256=data.source_sha256,
            preview_sha256=data.preview_sha256,
            approval_reference=data.approval_reference,
            actor=current_user,
            request=request,
        )
    except svc.ImportFileError as exc:
        raise _http_error(exc) from None
    return ExaminationImportReport(**svc.batch_report(batch))


@router.post("/{batch_id}/apply", response_model=ExaminationImportReport)
def apply(
    batch_id: uuid.UUID,
    request: Request,
    confirm: Annotated[bool, Query()] = False,
    skip_invalid: Annotated[bool, Query()] = False,
    current_user: User = Depends(require_permission(_IMPORT)),
    db: DBSession = Depends(get_db),
) -> ExaminationImportReport:
    """Apply the approved batch in one transaction."""
    if not confirm:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": {
                    "code": "IMPORT_CONFIRMATION_REQUIRED",
                    "message": "Review the batch and confirm the apply explicitly.",
                }
            },
        )
    try:
        batch = svc.apply_batch(
            db,
            batch_id,
            current_user,
            skip_invalid=skip_invalid,
            request=request,
        )
    except svc.ImportFileError as exc:
        raise _http_error(exc) from None
    return ExaminationImportReport(**svc.batch_report(batch))


@router.post("/{batch_id}/reversal", response_model=ExaminationImportReport)
def reverse(
    batch_id: uuid.UUID,
    data: ExaminationImportReversal,
    request: Request,
    current_user: User = Depends(require_permission(_IMPORT)),
    db: DBSession = Depends(get_db),
) -> ExaminationImportReport:
    """Mark the batch reversed. No result row is deleted."""
    try:
        batch = svc.reverse_batch(
            db,
            batch_id,
            reason=data.reason,
            confirm_sha256=data.confirm_sha256,
            actor=current_user,
            request=request,
        )
    except svc.ImportFileError as exc:
        raise _http_error(exc) from None
    return ExaminationImportReport(**svc.batch_report(batch))
