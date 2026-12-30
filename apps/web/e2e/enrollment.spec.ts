import { expect, test, type Page } from "@playwright/test";

import { API_BASE, USERS, app } from "./accounts";

/**
 * Stage C1 section enrollment.
 *
 * These tests use the disposable E2E stack. A unique section is created through
 * the API inside the signed-in browser context, so the assertions do not depend
 * on which demo classes happen to have space. The dialog itself is driven only
 * through visible controls.
 */

async function login(page: Page, role: keyof typeof USERS) {
  const user = USERS[role];
  await page.goto(app("/login"));
  await page.getByLabel(/email/i).fill(user.email);
  await page.getByLabel(/password/i).fill(user.password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await page.waitForURL(/\/en\/app/, { timeout: 25_000 });
}

async function createSection(page: Page, label: string, capacity = 10) {
  const periods = await (
    await page.request.get(`${API_BASE}/api/v1/academics/periods?page_size=50`)
  ).json();
  const period =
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
      capacity,
      status: "ACTIVE",
    },
  });
  expect(response.ok()).toBeTruthy();
  return (await response.json()) as { id: string; course_code: string | null };
}

async function students(page: Page, count: number) {
  const response = await page.request.get(
    `${API_BASE}/api/v1/students?page_size=${count + 2}&status=ACTIVE`,
  );
  expect(response.ok()).toBeTruthy();
  const body = await response.json();
  return body.items.slice(0, count) as {
    id: string;
    student_id: string;
    first_name: string;
    last_name: string;
  }[];
}

function sectionCard(page: Page, courseCode: string, label: string) {
  return page
    .locator("div.overflow-hidden.rounded-lg")
    .filter({ hasText: `${courseCode} · ${label}` })
    .first();
}

async function openDialog(page: Page, card: ReturnType<typeof sectionCard>) {
  await card.getByRole("button", { name: "Manage enrollments" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByRole("heading", { name: "Section enrollments" })).toBeVisible();
  return dialog;
}

async function selectStudent(
  page: Page,
  dialog: ReturnType<Page["getByRole"]>,
  student: { student_id: string; first_name: string; last_name: string },
) {
  await dialog.getByLabel("Search students").fill(student.student_id);
  await dialog.getByRole("button", { name: "Search" }).click();
  await dialog
    .getByRole("button")
    .filter({ hasText: student.student_id })
    .first()
    .click();
  await expect(dialog.getByText(`${student.first_name} ${student.last_name}`).first()).toBeVisible();
}

test.describe("section enrollment", () => {
  test("admin enrolls a student and the section count refreshes", async ({ page }) => {
    const label = `E2E-${Date.now().toString().slice(-6)}`;
    await login(page, "admin");
    const section = await createSection(page, label);
    const [student] = await students(page, 1);

    await page.goto(app("/app/academics"));
    await expect(page.getByRole("heading", { name: /academics/i }).first()).toBeVisible();

    const card = sectionCard(page, section.course_code ?? "", label);
    await expect(card).toBeVisible();
    const dialog = await openDialog(page, card);

    await expect(dialog.getByText("No students are enrolled in this section.")).toBeVisible();
    await expect(dialog.locator("dd").filter({ hasText: "10 seats available" })).toBeVisible();

    await selectStudent(page, dialog, student);
    await expect(dialog.getByText("Program", { exact: true }).first()).toBeVisible();
    await expect(dialog.getByText("Intake", { exact: true }).first()).toBeVisible();

    await dialog.getByRole("button", { name: "Enroll student" }).click();
    await expect(dialog.getByText("Student enrolled.").first()).toBeVisible();
    await expect(
      dialog.getByText(`${student.first_name} ${student.last_name}`).first(),
    ).toBeVisible();

    await dialog.getByRole("button", { name: "Close" }).last().click();
    await expect(card.getByText("1 of 10")).toBeVisible();
  });

  test("duplicate enrollment is blocked in the dialog", async ({ page }) => {
    const label = `E2E-D-${Date.now().toString().slice(-6)}`;
    await login(page, "admin");
    const section = await createSection(page, label);
    const [student] = await students(page, 1);

    await page.goto(app("/app/academics"));
    const card = sectionCard(page, section.course_code ?? "", label);
    await expect(card).toBeVisible();

    let dialog = await openDialog(page, card);
    await selectStudent(page, dialog, student);
    await dialog.getByRole("button", { name: "Enroll student" }).click();
    await expect(dialog.getByText("Student enrolled.").first()).toBeVisible();
    await dialog.getByRole("button", { name: "Close" }).last().click();

    dialog = await openDialog(page, card);
    await selectStudent(page, dialog, student);
    await expect(
      dialog.getByText("This student is already enrolled in this section."),
    ).toBeVisible();
    await expect(dialog.getByRole("button", { name: "Enroll student" })).toBeDisabled();
  });

  test("management enrolls and drops, and Teacher sees no trigger", async ({ page }) => {
    const label = `E2E-M-${Date.now().toString().slice(-6)}`;
    await login(page, "management");
    const section = await createSection(page, label);
    const [first, second] = await students(page, 2);

    await page.goto(app("/app/academics"));
    let card = sectionCard(page, section.course_code ?? "", label);
    await expect(card).toBeVisible();

    let dialog = await openDialog(page, card);
    await selectStudent(page, dialog, first);
    await dialog.getByRole("button", { name: "Enroll student" }).click();
    await expect(dialog.getByText("Student enrolled.").first()).toBeVisible();

    await dialog.getByLabel("Search students").fill(second.student_id);
    await dialog.getByRole("button", { name: "Search" }).click();
    await dialog
      .getByRole("button")
      .filter({ hasText: second.student_id })
      .first()
      .click();
    await dialog.getByRole("button", { name: "Enroll student" }).click();
    await expect(dialog.getByText("Student enrolled.").first()).toBeVisible();

    await dialog
      .getByRole("button", { name: `Drop ${first.first_name} ${first.last_name}` })
      .click();
    await expect(dialog.getByText("Enrollment dropped. The record keeps its history.").first()).toBeVisible();
    await expect(
      dialog.getByRole("button", { name: `Drop ${first.first_name} ${first.last_name}` }),
    ).toHaveCount(0);

    await dialog.getByRole("button", { name: "Close" }).last().click();
    await expect(card.getByText("1 of 10")).toBeVisible();

    await page.context().clearCookies();
    await login(page, "teacher");
    await page.goto(app("/app/academics"));
    await expect(page.getByRole("heading", { name: /academics/i }).first()).toBeVisible();
    await expect(page.getByRole("button", { name: "Manage enrollments" })).toHaveCount(0);
  });

  test("all five locales render the enrollment trigger", async ({ page }) => {
    await login(page, "admin");
    const labels: [string, string][] = [
      ["en", "Manage enrollments"],
      ["zh", "管理选课"],
      ["fr", "Gérer les inscriptions"],
      ["ru", "Управление зачислением"],
      ["ar", "إدارة التسجيل"],
    ];
    for (const [locale, label] of labels) {
      await page.goto(`/${locale}/app/academics`);
      await expect(page.getByRole("button", { name: label }).first()).toBeVisible();
    }
  });

  test("Arabic renders the dialog right to left", async ({ page }) => {
    await login(page, "admin");
    await page.goto("/ar/app/academics");
    await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
    const trigger = page.getByRole("button", { name: "إدارة التسجيل" }).first();
    await expect(trigger).toBeVisible();
    await trigger.click();
    const dialog = page.getByRole("dialog");
    await expect(
      dialog.getByRole("heading", { name: "التسجيل في الشعبة" }),
    ).toBeVisible();
    await expect(dialog.getByText("السعة", { exact: true })).toBeVisible();
    await expect(dialog.getByText("إضافة طالب", { exact: true })).toBeVisible();
  });
});
