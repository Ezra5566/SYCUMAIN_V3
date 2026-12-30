"""Request and response shapes for the historical result importer."""

from __future__ import annotations

import uuid  # noqa: TC003 - Pydantic resolves the annotations at runtime
from datetime import datetime  # noqa: TC003 - Pydantic resolves the annotations

from pydantic import BaseModel, ConfigDict, Field


class ExaminationImportRowRead(BaseModel):
    """One file row and what validation or application decided."""

    row_number: int
    student_number: str
    student_id: uuid.UUID | None = None
    score: float | None = None
    letter_grade: str | None = None
    note: str | None = None
    #: VALID / IMPORTED / SKIPPED / ERROR
    status: str
    outcome_code: str | None = None
    outcome_message: str | None = None
    result_id: uuid.UUID | None = None

    model_config = ConfigDict(from_attributes=True)


class ExaminationImportReport(BaseModel):
    """A batch's identity, approval state and row outcomes."""

    id: uuid.UUID
    examination_id: uuid.UUID
    academic_period_id: uuid.UUID
    source_name: str
    source_reference: str
    source_sha256: str
    preview_sha256: str
    status: str
    created_by_id: uuid.UUID
    approved_by_id: uuid.UUID | None = None
    approved_at: datetime | None = None
    approval_reference: str | None = None
    applied_at: datetime | None = None
    reversed_at: datetime | None = None
    reversal_reason: str | None = None
    created_at: datetime

    total: int
    valid: int
    imported: int
    skipped: int
    failed: int

    rows: list[ExaminationImportRowRead]

    model_config = ConfigDict(from_attributes=True)


class ExaminationImportList(BaseModel):
    items: list[ExaminationImportReport]
    total: int


class ExaminationImportApproval(BaseModel):
    """The approver restates both digests they are approving."""

    model_config = ConfigDict(extra="forbid")

    source_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    preview_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")
    approval_reference: str = Field(..., min_length=1, max_length=200)


class ExaminationImportReversal(BaseModel):
    """A reversal keeps the rows; it needs a reason and the frozen digest."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(..., min_length=10, max_length=500)
    confirm_sha256: str = Field(..., pattern=r"^[0-9a-f]{64}$")


__all__ = [
    "ExaminationImportApproval",
    "ExaminationImportList",
    "ExaminationImportReport",
    "ExaminationImportReversal",
    "ExaminationImportRowRead",
]
