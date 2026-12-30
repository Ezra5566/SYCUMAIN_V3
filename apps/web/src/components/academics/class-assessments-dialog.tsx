"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { ClipboardList, Loader2, Plus } from "lucide-react";
import {
  createAssessment,
  listAssessments,
  type AssessmentPayload,
} from "@/lib/academic-api";
import { examinationApi } from "@/lib/examination-api";
import { useAuth } from "@/lib/auth-context";
import { normalizeApiError, type NormalizedError } from "@/lib/api-error";
import { useErrorMessage } from "@/lib/use-error-message";
import { Link } from "@/i18n/navigation";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { LoadingState } from "@/components/ui/loading-state";
import { StatusBadge } from "@/components/ui/status-badge";
import { toast } from "@/components/ui/toast";
import type { Assessment, ClassSection } from "@/types/academic";
import type { Examination } from "@/types/examination";

const ASSESSMENT_TYPES = [
  "ASSIGNMENT",
  "QUIZ",
  "MIDTERM",
  "FINAL",
  "PROJECT",
  "OTHER",
] as const;

/**
 * Assessment setup for one class section.
 *
 * Assessments belong to a section in the current backend. No examination table
 * references an assessment, so the dialog never claims a link: it lists the
 * assessments stored on the section and, separately, the examinations that use
 * the section. Examination results stay on the Examinations page.
 *
 * The API remains the authority on validation, class scope and permissions.
 * Create is only offered with `academic.manage_classes`; the server checks it
 * again and also refuses assessments for sections outside the caller's scope.
 */
export function ClassAssessmentsDialog({ section }: { section: ClassSection }) {
  const t = useTranslations("academics.assessmentsDialog");
  const tAcademic = useTranslations("academics");
  const tExams = useTranslations("examinations");
  const tCommon = useTranslations("common");
  const localizeError = useErrorMessage();
  const format = useFormatter();
  const { hasPermission } = useAuth();
  const canCreate = hasPermission("academic.manage_classes");
  const canViewExams = hasPermission("exams.view");

  const [open, setOpen] = useState(false);
  const [assessments, setAssessments] = useState<Assessment[]>([]);
  const [examinations, setExaminations] = useState<Examination[]>([]);
  const [loading, setLoading] = useState(false);
  const [examsLoading, setExamsLoading] = useState(false);
  const [examsFailed, setExamsFailed] = useState(false);
  const [listError, setListError] = useState<NormalizedError | null>(null);
  const [formError, setFormError] = useState<NormalizedError | null>(null);
  const [success, setSuccess] = useState("");
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const [name, setName] = useState("");
  const [assessmentType, setAssessmentType] =
    useState<AssessmentPayload["assessment_type"]>("QUIZ");
  const [maxScore, setMaxScore] = useState("100");
  const [weight, setWeight] = useState("1");
  const [dueDate, setDueDate] = useState("");

  const typeOptions = useMemo(
    () =>
      ASSESSMENT_TYPES.map((value) => ({
        value,
        label: tAcademic(`assessmentType.${value}`),
      })),
    [tAcademic],
  );

  const loadAssessments = useCallback(async () => {
    setLoading(true);
    setListError(null);
    try {
      setAssessments(await listAssessments(section.id));
    } catch (error) {
      setAssessments([]);
      setListError(normalizeApiError(error, "assessments"));
    } finally {
      setLoading(false);
    }
  }, [section.id]);

  const loadExaminations = useCallback(async () => {
    if (!canViewExams) return;
    setExamsLoading(true);
    setExamsFailed(false);
    try {
      const page = await examinationApi.list({
        periodId: section.academic_period_id,
        pageSize: 100,
      });
      setExaminations(
        page.items.filter((examination) =>
          examination.sections.some(
            (candidate) => candidate.class_section_id === section.id,
          ),
        ),
      );
    } catch {
      // The assessment list must still work when examination visibility is
      // narrower. The panel shows its own error state rather than failing both.
      setExaminations([]);
      setExamsFailed(true);
    } finally {
      setExamsLoading(false);
    }
  }, [canViewExams, section.academic_period_id, section.id]);

  useEffect(() => {
    if (!open) return;
    setSuccess("");
    setFormError(null);
    setFormOpen(false);
    void loadAssessments();
    void loadExaminations();
  }, [open, loadAssessments, loadExaminations]);

  function close() {
    setOpen(false);
    setListError(null);
    setFormError(null);
    setSuccess("");
    setFormOpen(false);
  }

  function resetForm() {
    setName("");
    setAssessmentType("QUIZ");
    setMaxScore("100");
    setWeight("1");
    setDueDate("");
  }

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const maximum = Number(maxScore);
    const weightValue = Number(weight);
    if (!name.trim()) {
      toast.error(t("nameRequired"));
      return;
    }
    if (!Number.isFinite(maximum) || maximum <= 0) {
      toast.error(t("maxScoreInvalid"));
      return;
    }
    if (!Number.isFinite(weightValue) || weightValue < 0) {
      toast.error(t("weightInvalid"));
      return;
    }

    setSaving(true);
    setFormError(null);
    setSuccess("");
    try {
      await createAssessment(section.id, {
        name: name.trim(),
        assessment_type: assessmentType,
        max_score: maximum,
        weight: weightValue,
        due_date: dueDate || null,
      });
      setSuccess(t("createSuccess"));
      resetForm();
      setFormOpen(false);
      await loadAssessments();
    } catch (error) {
      setFormError(normalizeApiError(error, "create assessment"));
    } finally {
      setSaving(false);
    }
  }

  const localizedListError = localizeError(listError);
  const localizedFormError = localizeError(formError);
  const formatDate = (value: string) =>
    format.dateTime(new Date(`${value}T00:00:00Z`), {
      dateStyle: "medium",
      timeZone: "UTC",
    });

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) setOpen(true);
        else close();
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <ClipboardList className="me-1 h-3.5 w-3.5" aria-hidden="true" />
          {t("action")}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>
            {t("description", { section: section.section_code ?? section.id })}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {success && (
            <p
              role="status"
              className="rounded-md border border-success/40 bg-success-soft px-3 py-2 text-sm text-success"
            >
              {success}
            </p>
          )}

          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">{t("listTitle")}</h3>
              {canCreate && !formOpen && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => {
                    setSuccess("");
                    setFormError(null);
                    setFormOpen(true);
                  }}
                >
                  <Plus className="me-1 h-4 w-4" aria-hidden="true" />
                  {t("add")}
                </Button>
              )}
            </div>

            {loading ? (
              <LoadingState message={tCommon("states.loading")} />
            ) : listError ? null : assessments.length === 0 ? (
              <EmptyState title={t("emptyTitle")} message={t("emptyMessage")} />
            ) : (
              <ul className="divide-y divide-border/60 rounded-lg border border-border/70">
                {assessments.map((assessment) => (
                  <li key={assessment.id} className="p-3 text-sm">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate font-medium">{assessment.name}</p>
                        <p className="text-xs text-muted-foreground">
                          {tAcademic(`assessmentType.${assessment.assessment_type}`)}
                        </p>
                      </div>
                      <div className="text-end text-xs text-muted-foreground">
                        <p className="tabular-nums">
                          {t("maxScoreValue", { score: assessment.max_score })}
                        </p>
                        <p className="tabular-nums">
                          {t("weightValue", { weight: assessment.weight })}
                        </p>
                      </div>
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {assessment.due_date
                        ? t("dueDateValue", { date: formatDate(assessment.due_date) })
                        : t("noDueDate")}
                    </p>
                  </li>
                ))}
              </ul>
            )}

            {!canCreate && (
              <p className="text-xs text-muted-foreground">{t("readOnly")}</p>
            )}

            {listError && (
              <div role="alert" className="rounded-md border border-destructive/40 p-3">
                <p className="text-sm text-destructive">
                  {localizedListError.message}
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-2"
                  onClick={() => void loadAssessments()}
                >
                  {tCommon("actions.retry")}
                </Button>
              </div>
            )}

            {formOpen && canCreate && (
              <form
                onSubmit={(event) => void submit(event)}
                className="space-y-3 rounded-lg border border-border/80 bg-muted/20 p-3"
              >
                <p className="text-sm font-semibold">{t("formTitle")}</p>
                <div>
                  <label
                    htmlFor={`assessment-name-${section.id}`}
                    className="text-xs font-medium text-muted-foreground"
                  >
                    {t("name")}
                  </label>
                  <Input
                    id={`assessment-name-${section.id}`}
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    maxLength={200}
                    className="mt-1"
                  />
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor={`assessment-type-${section.id}`}
                      className="text-xs font-medium text-muted-foreground"
                    >
                      {t("type")}
                    </label>
                    <select
                      id={`assessment-type-${section.id}`}
                      value={assessmentType}
                      onChange={(event) =>
                        setAssessmentType(
                          event.target.value as AssessmentPayload["assessment_type"],
                        )
                      }
                      className="mt-1 h-10 w-full rounded-md border border-input bg-background px-3 text-sm"
                    >
                      {typeOptions.map((option) => (
                        <option key={option.value} value={option.value}>
                          {option.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label
                      htmlFor={`assessment-due-${section.id}`}
                      className="text-xs font-medium text-muted-foreground"
                    >
                      {t("dueDate")}
                    </label>
                    <Input
                      id={`assessment-due-${section.id}`}
                      type="date"
                      dir="ltr"
                      value={dueDate}
                      onChange={(event) => setDueDate(event.target.value)}
                      className="mt-1"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor={`assessment-max-${section.id}`}
                      className="text-xs font-medium text-muted-foreground"
                    >
                      {t("maxScore")}
                    </label>
                    <Input
                      id={`assessment-max-${section.id}`}
                      type="number"
                      dir="ltr"
                      min={0}
                      step="any"
                      value={maxScore}
                      onChange={(event) => setMaxScore(event.target.value)}
                      className="mt-1"
                    />
                    <p className="mt-1 text-xs text-muted-foreground">
                      {t("maxScoreHint")}
                    </p>
                  </div>
                  <div>
                    <label
                      htmlFor={`assessment-weight-${section.id}`}
                      className="text-xs font-medium text-muted-foreground"
                    >
                      {t("weight")}
                    </label>
                    <Input
                      id={`assessment-weight-${section.id}`}
                      type="number"
                      dir="ltr"
                      min={0}
                      step="any"
                      value={weight}
                      onChange={(event) => setWeight(event.target.value)}
                      className="mt-1"
                    />
                    <p className="mt-1 text-xs text-muted-foreground">
                      {t("weightHint")}
                    </p>
                  </div>
                </div>
                {formError && (
                  <p
                    role="alert"
                    className="rounded-md border border-destructive/40 px-3 py-2 text-sm text-destructive"
                  >
                    {localizedFormError.message}
                  </p>
                )}
                <div className="flex flex-wrap gap-2">
                  <Button type="submit" size="sm" disabled={saving}>
                    {saving ? (
                      <>
                        <Loader2
                          className="me-1 h-4 w-4 animate-spin"
                          aria-hidden="true"
                        />
                        {t("creating")}
                      </>
                    ) : (
                      t("create")
                    )}
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      resetForm();
                      setFormError(null);
                      setFormOpen(false);
                    }}
                    disabled={saving}
                  >
                    {tCommon("actions.cancel")}
                  </Button>
                </div>
              </form>
            )}

          </div>

          <div className="space-y-2 border-t border-border/70 pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold">{t("examsTitle")}</h3>
              {canViewExams && (
                <Link
                  href="/app/examinations"
                  className="text-xs font-medium text-primary underline-offset-4 hover:underline"
                >
                  {t("openExams")}
                </Link>
              )}
            </div>
            <p className="text-xs text-muted-foreground">{t("examsHint")}</p>

            {!canViewExams ? (
              <p className="text-sm text-muted-foreground">
                {t("examsUnavailable")}
              </p>
            ) : examsLoading ? (
              <p className="text-sm text-muted-foreground">
                {tCommon("states.loading")}
              </p>
            ) : examsFailed ? (
              <div role="alert" className="flex flex-wrap items-center gap-2">
                <p className="text-sm text-destructive">{t("examsError")}</p>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void loadExaminations()}
                >
                  {tCommon("actions.retry")}
                </Button>
              </div>
            ) : examinations.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("examsEmpty")}</p>
            ) : (
              <ul className="divide-y divide-border/60 rounded-lg border border-border/70">
                {examinations.map((examination) => (
                  <li
                    key={examination.id}
                    className="flex flex-wrap items-center justify-between gap-2 p-2.5 text-sm"
                  >
                    <div className="min-w-0">
                      <p className="truncate font-medium">{examination.title}</p>
                      <p className="text-xs text-muted-foreground">
                        {tExams(`types.${examination.examination_type}`)} ·{" "}
                        {formatDate(examination.exam_date)}
                      </p>
                    </div>
                    {examination.status === "CANCELLED" ? (
                      <StatusBadge tone="danger">{tExams("cancelled")}</StatusBadge>
                    ) : examination.published_at ? (
                      <StatusBadge tone="success">{tExams("published")}</StatusBadge>
                    ) : (
                      <StatusBadge tone="muted">{tExams("unpublished")}</StatusBadge>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={close}>
            {tCommon("actions.close")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
