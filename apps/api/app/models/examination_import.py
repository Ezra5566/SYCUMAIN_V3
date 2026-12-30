"""Historical examination-result import batches and their staged rows.

One batch is one examination. The batch keeps the source identity, the exact
checksums that were approved, the two people involved and the outcome of every
row. Nothing is written to ``examination_results`` until the batch is approved
and applied.

The rows are staging data, not results. A row records what the file said and
what validation decided; ``result_id`` is set only after the row is applied.
Deleting a batch would delete its provenance, so batches are never deleted by
the application.
"""

from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal  # noqa: TC003 - SQLAlchemy resolves the annotation

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base


class ExaminationImportStatus(enum.StrEnum):
    """Lifecycle of one frozen preview."""

    READY = "READY"
    APPROVED = "APPROVED"
    APPLIED = "APPLIED"
    REVERSED = "REVERSED"
    REJECTED = "REJECTED"


class ExaminationImportBatch(Base):
    """One CSV preview, its approval and its application."""

    __tablename__ = "examination_import_batches"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("examinations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    #: Denormalized from the examination so the batch's period is fixed even if
    #: the examination row is later edited. The service compares the two.
    academic_period_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("academic_periods.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_reference: Mapped[str] = mapped_column(String(200), nullable=False)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    preview_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=ExaminationImportStatus.READY.value
    )
    counts_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)

    created_by_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_reference: Mapped[str | None] = mapped_column(String(200))

    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reversed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    reversal_reason: Mapped[str | None] = mapped_column(String(500))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "status IN ('READY','APPROVED','APPLIED','REVERSED','REJECTED')",
            name="ck_examination_import_status",
        ),
        # Approval is all-or-nothing, and the approver is never the creator.
        CheckConstraint(
            "(approved_at IS NULL AND approved_by_id IS NULL "
            "AND approval_reference IS NULL) OR (approved_at IS NOT NULL "
            "AND approved_by_id IS NOT NULL AND approval_reference IS NOT NULL "
            "AND approved_by_id <> created_by_id)",
            name="ck_examination_import_approval",
        ),
        # Reversal is all-or-nothing and is a terminal batch state.
        CheckConstraint(
            "(reversed_at IS NULL AND reversed_by_id IS NULL "
            "AND reversal_reason IS NULL) OR (reversed_at IS NOT NULL "
            "AND reversed_by_id IS NOT NULL AND reversal_reason IS NOT NULL "
            "AND status = 'REVERSED')",
            name="ck_examination_import_reversal",
        ),
        Index("ix_examination_import_exam_status", "examination_id", "status"),
    )

    rows: Mapped[list[ExaminationImportRow]] = relationship(
        back_populates="batch",
        cascade="all, delete-orphan",
        order_by="ExaminationImportRow.row_number",
    )


class ExaminationImportRow(Base):
    """One staged file row and its outcome."""

    __tablename__ = "examination_import_rows"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("examination_import_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    student_number: Mapped[str] = mapped_column(String(50), nullable=False)
    student_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("students.id", ondelete="RESTRICT")
    )
    score: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    letter_grade: Mapped[str | None] = mapped_column(String(5))
    note: Mapped[str | None] = mapped_column(String(500))

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome_code: Mapped[str | None] = mapped_column(String(80))
    outcome_message: Mapped[str | None] = mapped_column(String(500))
    result_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("examination_results.id", ondelete="RESTRICT")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, nullable=False
    )

    __table_args__ = (
        UniqueConstraint(
            "batch_id", "row_number", name="uq_examination_import_row_number"
        ),
        Index("ix_examination_import_row_status", "batch_id", "status"),
    )

    batch: Mapped[ExaminationImportBatch] = relationship(back_populates="rows")


__all__ = [
    "ExaminationImportBatch",
    "ExaminationImportRow",
    "ExaminationImportStatus",
]
