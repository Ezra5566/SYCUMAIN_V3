"use client";

import { useCallback, useEffect, useState } from "react";
import { useFormatter, useTranslations } from "next-intl";
import { Loader2, Search, UserPlus, UserRoundMinus, Users } from "lucide-react";
import {
  dropEnrollment,
  enrollStudent,
  listClassSections,
  listEnrollments,
} from "@/lib/academic-api";
import { studentApi } from "@/lib/student-api";
import { normalizeApiError, type NormalizedError } from "@/lib/api-error";
import { useErrorMessage } from "@/lib/use-error-message";
import { useStatusLabel } from "@/lib/use-status-label";
import { sectionLabel } from "@/lib/academic-display";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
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
import { StatusBadge, toneForStatus } from "@/components/ui/status-badge";
import { toast } from "@/components/ui/toast";
import type { ClassSection, Enrollment } from "@/types/academic";
import type { StudentBrief, StudentDetail } from "@/types/student";

/**
 * Section enrollment for Admin and Management.
 *
 * The dialog calls the existing enrollment endpoints and never decides
 * eligibility itself. It shows the student's recorded programme, offering and
 * intake, the section's capacity and the current roster, and the API remains
 * the authority on capacity, duplicates and earlier-intake authorization.
 *
 * A caller only renders this component when it holds
 * `academic.manage_enrollment`; the API checks the same permission again.
 */
export function ClassEnrollmentsDialog({
  section,
  onSaved,
}: {
  section: ClassSection;
  onSaved: () => Promise<void> | void;
}) {
  const t = useTranslations("academics.enrollmentDialog");
  const tAcademic = useTranslations("academics");
  const tCommon = useTranslations("common");
  const localizeError = useErrorMessage();
  const statusLabel = useStatusLabel();
  const format = useFormatter();

  const [open, setOpen] = useState(false);
  const [sections, setSections] = useState<ClassSection[]>([]);
  const [selectedSectionId, setSelectedSectionId] = useState(section.id);
  const [roster, setRoster] = useState<Enrollment[]>([]);
  const [loading, setLoading] = useState(false);
  const [rosterLoading, setRosterLoading] = useState(false);
  const [failure, setFailure] = useState<NormalizedError | null>(null);
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);

  const [query, setQuery] = useState("");
  const [results, setResults] = useState<StudentBrief[]>([]);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [selected, setSelected] = useState<StudentBrief | null>(null);
  const [detail, setDetail] = useState<StudentDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [reason, setReason] = useState("");
  const [reference, setReference] = useState("");

  const currentSection =
    sections.find((candidate) => candidate.id === selectedSectionId) ?? section;
  const capacity = currentSection.capacity ?? null;
  const seatsLeft =
    capacity === null ? null : Math.max(0, capacity - currentSection.enrolled_count);
  const sectionOpen =
    currentSection.status === "PLANNED" || currentSection.status === "ACTIVE";
  const isFull = seatsLeft === 0;
  const activeCount = roster.filter((row) => row.status === "ENROLLED").length;
  const alreadyEnrolled =
    selected !== null &&
    roster.some(
      (row) => row.status === "ENROLLED" && row.student_id === selected.id,
    );
  const programMatch =
    detail?.program_offering_id && currentSection.program_offerings.length > 0
      ? currentSection.program_offerings.some(
          (offering) => offering.id === detail.program_offering_id,
        )
      : null;

  const loadRoster = useCallback(async (classId: string) => {
    setRosterLoading(true);
    try {
      setRoster(await listEnrollments(classId));
    } finally {
      setRosterLoading(false);
    }
  }, []);

  const load = useCallback(
    async (classId: string) => {
      setLoading(true);
      setFailure(null);
      try {
        const [sectionPage] = await Promise.all([
          listClassSections(1, 100, undefined, section.academic_period_id),
          loadRoster(classId),
        ]);
        setSections(sectionPage.items);
      } catch (error) {
        setFailure(normalizeApiError(error, "enrollments"));
      } finally {
        setLoading(false);
      }
    },
    [section.academic_period_id, loadRoster],
  );

  useEffect(() => {
    if (!open) return;
    void load(selectedSectionId);
  }, [open, selectedSectionId, load]);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      return;
    }
    let active = true;
    setDetailLoading(true);
    studentApi
      .getStudent(selected.id)
      .then((record) => {
        if (active) setDetail(record);
      })
      .catch((error) => {
        if (active) setFailure(normalizeApiError(error, "student record"));
      })
      .finally(() => {
        if (active) setDetailLoading(false);
      });
    return () => {
      active = false;
    };
  }, [selected]);

  function resetStudent() {
    setQuery("");
    setResults([]);
    setSearched(false);
    setSelected(null);
    setDetail(null);
    setReason("");
    setReference("");
  }

  async function searchStudents(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const term = query.trim();
    if (!term) return;
    setSearching(true);
    setSearched(true);
    setFailure(null);
    try {
      const page = await studentApi.listStudents({ search: term, page_size: 10 });
      setResults(page.items);
    } catch (error) {
      setResults([]);
      setFailure(normalizeApiError(error, "student search"));
    } finally {
      setSearching(false);
    }
  }

  async function enroll() {
    if (!selected || !currentSection) return;
    setBusy(true);
    setFailure(null);
    setSuccess("");
    try {
      await enrollStudent(
        currentSection.id,
        selected.id,
        reason.trim()
          ? { reason: reason.trim(), reference: reference.trim() || undefined }
          : undefined,
      );
      const message = t("enrollSuccess");
      setSuccess(message);
      toast.success(message);
      resetStudent();
      await loadRoster(currentSection.id);
      await onSaved();
    } catch (error) {
      setFailure(normalizeApiError(error, "enroll student"));
    } finally {
      setBusy(false);
    }
  }

  async function drop(enrollment: Enrollment) {
    setBusy(true);
    setFailure(null);
    setSuccess("");
    try {
      await dropEnrollment(currentSection.id, enrollment.id);
      const message = t("dropSuccess");
      setSuccess(message);
      toast.success(message);
      await loadRoster(currentSection.id);
      await onSaved();
    } catch (error) {
      setFailure(normalizeApiError(error, "drop enrollment"));
    } finally {
      setBusy(false);
    }
  }

  const localized = localizeError(failure);
  const enrollmentBlocked = !selected
    ? null
    : alreadyEnrolled
      ? t("alreadyEnrolled")
      : !sectionOpen
        ? t("sectionUnavailable")
        : isFull
          ? t("full")
          : null;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) {
          setSuccess("");
          setFailure(null);
          setSelectedSectionId(section.id);
        }
      }}
    >
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <Users className="me-1 h-3.5 w-3.5" aria-hidden="true" />
          {t("open")}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[90vh] max-w-2xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("title")}</DialogTitle>
          <DialogDescription>{t("description")}</DialogDescription>
        </DialogHeader>

        {loading ? (
          <LoadingState message={tCommon("states.loading")} />
        ) : (
          <div className="space-y-4">
            <div className="rounded-xl border border-border/80 bg-muted/20 p-3">
              <label className="space-y-1.5 text-sm">
                <span className="font-medium">{t("section")}</span>
                <select
                  className="h-10 w-full rounded-md border border-input bg-background px-3"
                  value={selectedSectionId}
                  onChange={(event) => {
                    setSelectedSectionId(event.target.value);
                    setSuccess("");
                    setFailure(null);
                  }}
                >
                  {sections.length === 0 ? (
                    <option value={section.id}>{sectionLabel(section)}</option>
                  ) : (
                    sections.map((candidate) => {
                      const limit = candidate.capacity ?? null;
                      const left =
                        limit === null
                          ? null
                          : Math.max(0, limit - candidate.enrolled_count);
                      const suffix =
                        left === null
                          ? t("capacityUnknown")
                          : left === 0
                            ? t("fullShort")
                            : t("seatsLeft", { count: left });
                      return (
                        <option key={candidate.id} value={candidate.id}>
                          {sectionLabel(candidate)} · {suffix}
                        </option>
                      );
                    })
                  )}
                </select>
              </label>

              <dl className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                <div>
                  <dt className="text-muted-foreground">{t("course")}</dt>
                  <dd className="truncate font-medium">
                    {currentSection.course_code ?? tCommon("states.notSet")}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("sectionLabel")}</dt>
                  <dd className="font-medium">
                    {currentSection.section_code ?? tCommon("states.notSet")}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("capacity")}</dt>
                  <dd className="font-medium tabular-nums">
                    {capacity === null
                      ? tAcademic("capacityNotProvided")
                      : tAcademic("capacityCount", {
                          enrolled: currentSection.enrolled_count,
                          capacity,
                        })}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">{t("availability")}</dt>
                  <dd
                    className={cn(
                      "font-medium",
                      isFull && capacity !== null && "text-destructive",
                    )}
                  >
                    {seatsLeft === null
                      ? t("capacityUnknown")
                      : isFull
                        ? t("full")
                        : t("seatsLeft", { count: seatsLeft })}
                  </dd>
                </div>
              </dl>

              {currentSection.program_offerings.length > 0 && (
                <p className="mt-2 text-xs text-muted-foreground">
                  {t("program")}:{" "}
                  {currentSection.program_offerings
                    .map((offering) => offering.name)
                    .join(", ")}
                </p>
              )}
            </div>

            {success && (
              <p
                role="status"
                className="rounded-md border border-success/40 bg-success-soft px-3 py-2 text-sm text-success"
              >
                {success}
              </p>
            )}

            <div className="space-y-2 rounded-xl border border-border/80 p-3">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold">{t("addStudent")}</h3>
                <span className="text-xs text-muted-foreground tabular-nums">
                  {t("activeCount", { count: activeCount })}
                </span>
              </div>

              {selected ? (
                <div className="rounded-lg border border-border/70 bg-background p-3">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold">
                        {selected.first_name} {selected.last_name}
                      </p>
                      <p className="font-mono text-xs text-muted-foreground" dir="ltr">
                        {selected.student_id}
                      </p>
                    </div>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={resetStudent}
                      aria-label={t("clearStudent")}
                    >
                      {tCommon("actions.clear")}
                    </Button>
                  </div>

                  {detailLoading ? (
                    <p className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
                      <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                      {tCommon("states.loading")}
                    </p>
                  ) : detail ? (
                    <dl className="mt-3 grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
                      <div>
                        <dt className="text-muted-foreground">{t("program")}</dt>
                        <dd className="font-medium">
                          {detail.program_name ?? tCommon("states.notSet")}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("intake")}</dt>
                        <dd className="font-medium">
                          {detail.program_offering_period_name ??
                            tCommon("states.notSet")}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("offering")}</dt>
                        <dd className="font-medium">
                          {detail.program_offering_name ?? tCommon("states.notSet")}
                        </dd>
                      </div>
                      <div>
                        <dt className="text-muted-foreground">{t("status")}</dt>
                        <dd className="font-medium">{detail.status}</dd>
                      </div>
                    </dl>
                  ) : null}

                  {programMatch === true && (
                    <p className="mt-2 text-xs text-success">{t("programMatch")}</p>
                  )}
                  {programMatch === false && (
                    <p className="mt-2 text-xs text-warning">{t("programMismatch")}</p>
                  )}
                  {programMatch === null && (
                    <p className="mt-2 text-xs text-muted-foreground">
                      {t("programUnknown")}
                    </p>
                  )}

                  <div className="mt-3 space-y-2 rounded-lg bg-muted/25 p-2.5">
                    <p className="text-xs font-medium">{t("lateAuthorization")}</p>
                    <p className="text-[11px] text-muted-foreground">
                      {t("lateAuthorizationHint")}
                    </p>
                    <label className="block space-y-1 text-xs">
                      <span className="text-muted-foreground">{t("reason")}</span>
                      <input
                        value={reason}
                        onChange={(event) => setReason(event.target.value)}
                        placeholder={t("reasonPlaceholder")}
                        maxLength={500}
                        className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                      />
                    </label>
                    <label className="block space-y-1 text-xs">
                      <span className="text-muted-foreground">{t("reference")}</span>
                      <input
                        value={reference}
                        onChange={(event) => setReference(event.target.value)}
                        placeholder={t("referencePlaceholder")}
                        maxLength={200}
                        className="h-9 w-full rounded-md border border-input bg-background px-3 text-sm"
                      />
                    </label>
                  </div>

                  {enrollmentBlocked && (
                    <p role="status" className="mt-3 text-xs font-medium text-destructive">
                      {enrollmentBlocked}
                    </p>
                  )}

                  <Button
                    className="mt-3 w-full"
                    onClick={() => void enroll()}
                    disabled={busy || Boolean(enrollmentBlocked)}
                  >
                    {busy ? (
                      <Loader2 className="me-1 h-4 w-4 animate-spin" aria-hidden="true" />
                    ) : (
                      <UserPlus className="me-1 h-4 w-4" aria-hidden="true" />
                    )}
                    {busy ? t("enrolling") : t("enroll")}
                  </Button>
                </div>
              ) : (
                <>
                  <form onSubmit={(event) => void searchStudents(event)} className="flex gap-2">
                    <input
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                      placeholder={t("studentSearchPlaceholder")}
                      aria-label={t("studentSearch")}
                      className="h-10 min-w-0 flex-1 rounded-md border border-input bg-background px-3 text-sm"
                    />
                    <Button type="submit" variant="outline" disabled={searching || !query.trim()}>
                      {searching ? (
                        <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                      ) : (
                        <Search className="h-4 w-4" aria-hidden="true" />
                      )}
                      <span className="ms-1">{tCommon("actions.search")}</span>
                    </Button>
                  </form>

                  {searching ? (
                    <p className="text-xs text-muted-foreground">
                      {tCommon("states.loading")}
                    </p>
                  ) : searched && results.length === 0 ? (
                    <p className="text-xs text-muted-foreground">{t("noStudents")}</p>
                  ) : (
                    <ul className="max-h-48 space-y-1 overflow-y-auto">
                      {results.map((student) => (
                        <li key={student.id}>
                          <button
                            type="button"
                            onClick={() => {
                              setSelected(student);
                              setFailure(null);
                              setSuccess("");
                            }}
                            className="flex w-full items-center justify-between gap-3 rounded-md border border-border/70 px-3 py-2 text-start text-sm hover:bg-muted/40"
                          >
                            <span className="min-w-0">
                              <span className="block truncate font-medium">
                                {student.first_name} {student.last_name}
                              </span>
                              <span className="block font-mono text-xs text-muted-foreground" dir="ltr">
                                {student.student_id}
                              </span>
                            </span>
                            <span className="shrink-0 text-xs text-muted-foreground">
                              {t("selectStudent")}
                            </span>
                          </button>
                        </li>
                      ))}
                    </ul>
                  )}
                </>
              )}
            </div>

            <div className="space-y-2">
              <h3 className="text-sm font-semibold">{t("roster")}</h3>
              {rosterLoading ? (
                <p className="text-xs text-muted-foreground">
                  {tCommon("states.loading")}
                </p>
              ) : roster.length === 0 ? (
                <EmptyState title={t("rosterEmpty")} />
              ) : (
                <ul className="divide-y rounded-md border border-border/80">
                  {roster.map((row) => (
                    <li key={row.id} className="flex items-center justify-between gap-3 px-3 py-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-medium">
                          {row.student_name ?? tCommon("states.unknown")}
                        </p>
                        <p className="font-mono text-xs text-muted-foreground" dir="ltr">
                          {row.student_number ?? "—"}
                        </p>
                        <p className="mt-0.5 text-[11px] text-muted-foreground">
                          {format.dateTime(new Date(row.enrolled_at), {
                            dateStyle: "medium",
                          })}
                        </p>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <StatusBadge tone={toneForStatus(row.status)}>
                          {statusLabel(row.status, "academics.enrollmentStatus")}
                        </StatusBadge>
                        {row.status === "ENROLLED" && (
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={busy}
                            onClick={() => void drop(row)}
                            aria-label={`${t("drop")} ${row.student_name ?? ""}`}
                          >
                            <UserRoundMinus className="me-1 h-3.5 w-3.5" aria-hidden="true" />
                            {t("drop")}
                          </Button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {failure && (
              <p role="alert" className="text-sm text-destructive">
                {localized.message}
              </p>
            )}
          </div>
        )}

        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>
            {tCommon("actions.close")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
