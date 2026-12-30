import { expect, test, type Page } from "@playwright/test";

import { API_BASE, USERS, app } from "./accounts";

/**
 * Stage C2 assessment setup and examination result entry.
 *
 * The disposable stack supplies the seeded accounts. Every section, student
 * enrollment and examination used here is created through the API inside the
 * signed-in browser context, so the assertions do not depend on demo data.
 */

async function login(page: Page, role: keyof typeof USERS) {
  const user = USERS[role];
  await page.goto(app("/login"));
  await page.getByLabel(/email/i).fill(user.email);
  await page.getByLabel(/password/i).fill(user.password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await page.waitForURL(/\/en\/app/, { timeout: 25_000 });
}

async function createSection(
  page: Page,
  label: string,
  periodId?: string | null,
  offeringId?: string | null,
) {
  const periods = await (
    await page.request.get(`${API_BASE}/api/v1/academics/periods?page_size=50`)
  ).json();
  const period =
    (periodId
      ? periods.items.find((item: { id: string }) => item.id === periodId)
      : null) ??
    periods.items.find((item: { status: string }) => item.status === "ACTIVE") ??
    periods.items[0];
  const courses = await (
    await page.request.get(`${API_BASE}/api/v1/academics/courses?page_size=1`)
  ).json();
  const response = await page.request.post(`${API_BASE}/api/v1/academics/classes`, {
    data: {
      course_id: courses.items[0].id,
      academic_period_id: period.id,
      section_code: label,
      capacity: 10,
      status: "ACTIVE",
    },
  });
  expect(response.ok()).toBeTruthy();
  const section = (await response.json()) as {
    id: string;
    course_id: string;
    academic_period_id: string;
    course_code: string | null;
  };
  if (offeringId) {
    const linked = await page.request.put(
      `${API_BASE}/api/v1/academics/classes/${section.id}/program-offerings`,
      { data: { program_offering_ids: [offeringId] } },
    );
    expect(linked.ok()).toBeTruthy();
  }
  return section;
}

async function firstStudent(page: Page) {
  const response = await page.request.get(
    `${API_BASE}/api/v1/students?page_size=1&status=ACTIVE`,
  );
  expect(response.ok()).toBeTruthy();
  const brief = (await response.json()).items[0] as {
    id: string;
    student_id: string;
    first_name: string;
    last_name: string;
  };
  const detail = await page.request.get(`${API_BASE}/api/v1/students/${brief.id}`);
  expect(detail.ok()).toBeTruthy();
  return { ...brief, ...(await detail.json()) } as typeof brief & {
    program_offering_id: string | null;
    program_offering_period_id: string | null;
  };
}

function sectionCard(page: Page, label: string) {
  return page
    .locator("div.overflow-hidden.rounded-lg")
    .filter({ hasText: label })
    .first();
}

async function openAssessments(
  page: Page,
  label: string,
  trigger = "Assessments",
  heading = "Section assessments",
) {
  await page.goto(app("/app/academics"));
  const card = sectionCard(page, label);
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: trigger }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: heading })).toBeVisible();
  return dialog;
}

test.describe("assessment setup", () => {
  test("admin creates an assessment and the list refreshes", async ({ page }) => {
    const label = `C2-A-${Date.now().toString().slice(-6)}`;
    await login(page, "admin");
    const section = await createSection(page, label);

    let dialog = await openAssessments(page, label);
    await expect(dialog.getByText("No assessments", { exact: true })).toBeVisible();

    await dialog.getByRole("button", { name: "Add assessment" }).click();
    const name = `Quiz ${label}`;
    await dialog.getByLabel("Assessment name").fill(name);
    await dialog.getByLabel("Maximum score").fill("20");
    await dialog.getByLabel("Weight").fill("0.5");
    await dialog.getByLabel("Due date").fill("2026-12-20");
    await dialog.getByRole("button", { name: "Create assessment" }).click();

    await expect(dialog.getByText("Assessment created.").first()).toBeVisible();
    await expect(dialog.getByText(name, { exact: true })).toBeVisible();
    await expect(dialog.getByText("Maximum 20")).toBeVisible();

    const stored = await page.request.get(
      `${API_BASE}/api/v1/academics/classes/${section.id}/assessments`,
    );
    expect(stored.ok()).toBeTruthy();
    expect((await stored.json())[0].name).toBe(name);

    // Reopening reads the persisted row rather than the dialog's local state.
    await dialog.getByRole("button", { name: "Close" }).first().click();
    dialog = await openAssessments(page, label);
    await expect(dialog.getByText(name, { exact: true })).toBeVisible();
  });

  test("all five locales render the assessment trigger and Arabic is RTL", async ({
    page,
  }) => {
    const label = `C2-L-${Date.now().toString().slice(-6)}`;
    await login(page, "admin");
    await createSection(page, label);

    const locales: [string, string, string][] = [
      ["en", "Assessments", "Section assessments"],
      ["zh", "考核", "教学班考核"],
      ["fr", "Évaluations", "Évaluations de la section"],
      ["ru", "Оценивания", "Оценивания группы"],
      ["ar", "التقييمات", "تقييمات الشعبة"],
    ];
    for (const [locale, trigger, heading] of locales) {
      await page.goto(`/${locale}/app/academics`);
      const card = sectionCard(page, label);
      await expect(card).toBeVisible();
      await card.getByRole("button", { name: trigger }).click();
      const dialog = page.getByRole("dialog");
      await expect(dialog.getByRole("heading", { name: heading })).toBeVisible();
      if (locale === "ar") {
        await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
        await dialog.getByRole("button", { name: "إضافة تقييم" }).click();
        await expect(dialog.getByText("الدرجة العظمى")).toBeVisible();
      }
      await dialog
        .getByRole("button", { name: /إغلاق|关闭|Fermer|Закрыть|Close/ })
        .first()
        .click();
    }
  });

  test("student cannot reach the academic console", async ({ page }) => {
    await login(page, "student");
    await page.goto(app("/app/academics"));
    await page.waitForURL(/\/app\/timetable/, { timeout: 25_000 });
    await expect(page.getByRole("button", { name: "Assessments" })).toHaveCount(0);
  });
});

test.describe("examination result entry", () => {
  test("records a result, rejects an excessive score, and corrects instead of overwriting", async ({
    page,
  }) => {
    const label = `C2-R-${Date.now().toString().slice(-6)}`;
    await login(page, "admin");
    const student = await firstStudent(page);
    // The section must serve the student's current placement, otherwise the
    // server's eligibility rule correctly excludes them from the paper.
    const section = await createSection(
      page,
      label,
      student.program_offering_period_id,
      student.program_offering_id,
    );

    const enrolled = await page.request.post(
      `${API_BASE}/api/v1/academics/classes/${section.id}/enrollments`,
      {
        data: {
          student_id: student.id,
          // The selected student's current placement can belong to an earlier
          // intake than the active period, and late enrollment requires a
          // recorded admin authorization reason.
          authorization_reason: "Approved for examination result entry verification",
          authorization_reference: "E2E-C2",
        },
      },
    );
    expect(enrolled.ok()).toBeTruthy();

    const title = `Final ${label}`;
    const created = await page.request.post(`${API_BASE}/api/v1/examinations`, {
      data: {
        title,
        examination_type: "FINAL",
        course_id: section.course_id,
        academic_period_id: section.academic_period_id,
        exam_date: new Date().toISOString().slice(0, 10),
        start_time: "09:00:00",
        end_time: "11:00:00",
        max_score: 100,
        section_ids: [section.id],
      },
    });
    expect(created.ok()).toBeTruthy();

    await page.goto(app("/app/examinations"));
    const row = page.getByRole("row").filter({ hasText: title }).first();
    await expect(row).toBeVisible();
    await row.getByRole("button", { name: "View" }).click();

    const dialog = page.getByRole("dialog");
    await expect(dialog.getByRole("heading", { name: title })).toBeVisible();
    const studentName = `${student.first_name} ${student.last_name}`;
    await expect(dialog.getByText(studentName).first()).toBeVisible();
    await dialog.getByRole("button", { name: "Record result" }).click();

    const score = dialog.getByLabel("Score", { exact: true });
    await score.fill("125");
    await dialog.getByRole("button", { name: "Save result" }).click();
    await expect(page.getByText("Enter a score between 0 and 100.").first()).toBeVisible();
    await expect(dialog.getByText("No result recorded")).toBeVisible();

    await score.fill("82.5");
    await dialog.getByRole("button", { name: "Save result" }).click();
    await expect(page.getByText("Result recorded.").first()).toBeVisible();
    await expect(dialog.getByText("Score: 82.5")).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Correct" })).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Record result" })).toHaveCount(0);

    await dialog.getByRole("button", { name: "Correct" }).click();
    await score.fill("90");
    await dialog.getByLabel("Reason for the correction").fill("Too short");
    await dialog.getByRole("button", { name: "Save correction" }).click();
    await expect(
      page.getByText("At least 10 characters; the previous result is kept.").first(),
    ).toBeVisible();

    await dialog
      .getByLabel("Reason for the correction")
      .fill("Adjusted after a verified appeal");
    await dialog.getByRole("button", { name: "Save correction" }).click();
    await expect(page.getByText("Result corrected.").first()).toBeVisible();
    await expect(dialog.getByText("Score: 90")).toBeVisible();
    await expect(dialog.getByText("Correction history")).toBeVisible();
    await expect(dialog.getByText(/Score: 82\.5/)).toBeVisible();
  });
});
