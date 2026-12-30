"""Historical examination-result imports and non-destructive reversal.

Revision ID: c2d3e4f5a6b7
Revises: f3b7c2d9e6a1

Two new tables:

* ``examination_import_batches`` — one frozen CSV preview per examination,
  with the source identity, both digests, the two people involved and the
  reversal record.
* ``examination_import_rows`` — the staged file rows and their outcomes. A row
  points at the result it created only after the batch is applied.

One additive change to an existing table:

* ``examination_results`` gains ``reversed_at``, ``reversed_by_id`` and
  ``reversal_reason``. The row is never deleted. The partial unique index is
  replaced so a reversed row is outside it, which lets a corrected re-import
  coexist with the preserved history.

Existing columns, constraints and data are not rewritten. Downgrade removes
only what this revision added.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence

revision: str = "c2d3e4f5a6b7"
down_revision: str | Sequence[str] | None = "f3b7c2d9e6a1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _uuid():
    return postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "examination_import_batches",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("examination_id", _uuid(), nullable=False),
        sa.Column("academic_period_id", _uuid(), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("source_reference", sa.String(length=200), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("preview_sha256", sa.String(length=64), nullable=False),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="READY"
        ),
        sa.Column("counts_json", sa.JSON(), nullable=False),
        sa.Column("created_by_id", _uuid(), nullable=False),
        sa.Column("approved_by_id", _uuid(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_reference", sa.String(length=200), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_by_id", _uuid(), nullable=True),
        sa.Column("reversal_reason", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["examination_id"], ["examinations.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["academic_period_id"], ["academic_periods.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["reversed_by_id"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.CheckConstraint(
            "status IN ('READY','APPROVED','APPLIED','REVERSED','REJECTED')",
            name="ck_examination_import_status",
        ),
        sa.CheckConstraint(
            "(approved_at IS NULL AND approved_by_id IS NULL "
            "AND approval_reference IS NULL) OR (approved_at IS NOT NULL "
            "AND approved_by_id IS NOT NULL AND approval_reference IS NOT NULL "
            "AND approved_by_id <> created_by_id)",
            name="ck_examination_import_approval",
        ),
        sa.CheckConstraint(
            "(reversed_at IS NULL AND reversed_by_id IS NULL "
            "AND reversal_reason IS NULL) OR (reversed_at IS NOT NULL "
            "AND reversed_by_id IS NOT NULL AND reversal_reason IS NOT NULL "
            "AND status = 'REVERSED')",
            name="ck_examination_import_reversal",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_examination_import_batches_examination_id",
        "examination_import_batches",
        ["examination_id"],
    )
    op.create_index(
        "ix_examination_import_exam_status",
        "examination_import_batches",
        ["examination_id", "status"],
    )

    op.create_table(
        "examination_import_rows",
        sa.Column("id", _uuid(), nullable=False),
        sa.Column("batch_id", _uuid(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("student_number", sa.String(length=50), nullable=False),
        sa.Column("student_id", _uuid(), nullable=True),
        sa.Column("score", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("letter_grade", sa.String(length=5), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("outcome_code", sa.String(length=80), nullable=True),
        sa.Column("outcome_message", sa.String(length=500), nullable=True),
        sa.Column("result_id", _uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["examination_import_batches.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["students.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["result_id"], ["examination_results.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id", "row_number", name="uq_examination_import_row_number"
        ),
    )
    op.create_index(
        "ix_examination_import_rows_batch_id",
        "examination_import_rows",
        ["batch_id"],
    )
    op.create_index(
        "ix_examination_import_row_status",
        "examination_import_rows",
        ["batch_id", "status"],
    )

    op.add_column(
        "examination_results",
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "examination_results",
        sa.Column("reversed_by_id", _uuid(), nullable=True),
    )
    op.create_foreign_key(
        "fk_examination_results_reversed_by_id",
        "examination_results",
        "users",
        ["reversed_by_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column(
        "examination_results",
        sa.Column("reversal_reason", sa.String(length=500), nullable=True),
    )
    op.create_check_constraint(
        "ck_examination_result_reversal",
        "examination_results",
        "(reversed_at IS NULL AND reversed_by_id IS NULL "
        "AND reversal_reason IS NULL) OR (reversed_at IS NOT NULL "
        "AND reversed_by_id IS NOT NULL AND reversal_reason IS NOT NULL)",
    )

    op.drop_index(
        "uq_examination_result_current", table_name="examination_results"
    )
    op.create_index(
        "uq_examination_result_current",
        "examination_results",
        ["examination_id", "student_id"],
        unique=True,
        postgresql_where=sa.text("superseded_at IS NULL AND reversed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_examination_result_current", table_name="examination_results"
    )
    op.create_index(
        "uq_examination_result_current",
        "examination_results",
        ["examination_id", "student_id"],
        unique=True,
        postgresql_where=sa.text("superseded_at IS NULL"),
    )
    op.drop_constraint(
        "ck_examination_result_reversal",
        "examination_results",
        type_="check",
    )
    op.drop_constraint(
        "fk_examination_results_reversed_by_id",
        "examination_results",
        type_="foreignkey",
    )
    op.drop_column("examination_results", "reversal_reason")
    op.drop_column("examination_results", "reversed_by_id")
    op.drop_column("examination_results", "reversed_at")

    op.drop_index(
        "ix_examination_import_row_status",
        table_name="examination_import_rows",
    )
    op.drop_index(
        "ix_examination_import_rows_batch_id",
        table_name="examination_import_rows",
    )
    op.drop_table("examination_import_rows")

    op.drop_index(
        "ix_examination_import_exam_status",
        table_name="examination_import_batches",
    )
    op.drop_index(
        "ix_examination_import_batches_examination_id",
        table_name="examination_import_batches",
    )
    op.drop_table("examination_import_batches")
