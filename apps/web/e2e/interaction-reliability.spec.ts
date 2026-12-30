import { expect, test, type Page } from "@playwright/test";

import { LOCALE, USERS, app } from "./accounts";

/**
 * Interaction reliability — "a control does nothing until I reload the page".
 *
 * The reported symptom has no single cause, so these tests assert the
 * *properties* a working interaction must satisfy rather than the shape of one
 * particular bug:
 *
 *   - after any overlay closes, the page accepts input again (no leftover
 *     `pointer-events: none`, scroll lock or `aria-hidden` shell);
 *   - the same control can be used repeatedly without a reload;
 *   - navigation still responds afterwards, which is the only decisive proof
 *     that input reaches the application;
 *   - no uncaught runtime error is raised while doing it.
 *
 * Every assertion is on an observable outcome. There are no fixed sleeps: the
 * suite waits for the state it expects, so a slow machine cannot turn a working
 * interaction into a red test, and a genuinely stranded overlay cannot pass by
 * being clicked too early.
 */

type RuntimeIssue = { kind: "console" | "pageerror"; text: string };

/**
 * Console messages that report an HTTP status the application handles
 * deliberately.
 *
 * These are *not* suppressed: the HTTP outcome is asserted separately by
 * `watchResponses` below, which sees the URL and the status together and can
 * therefore tell a handled 404 apart from an unexpected failure. Here we only
 * drop the browser's duplicate notice, whose text carries neither the URL nor
 * the context needed to decide whether it was a defect.
 */
const RESOURCE_STATUS_NOTICE = /^Failed to load resource: the server responded with a status of \d{3}/;

/**
 * Endpoints whose 404/401 is an expected answer rather than a failure.
 *
 *  - `/auth/me` answers 401 for a signed-out visitor. The provider probes it on
 *    every page load to restore a session; on the login page there is nothing
 *    to restore, and the 401 is the correct answer.
 *  - `/students/me` answers 404 for an account that is not linked to a student
 *    record (every staff account). The profile page renders its "no record"
 *    empty state for exactly that status.
 */
const EXPECTED_PROBES = [/\/api\/v1\/auth\/me$/, /\/api\/v1\/students\/me$/];

/** Uncaught errors and unexpected console errors raised from this point on. */
function watchRuntime(page: Page): RuntimeIssue[] {
  const issues: RuntimeIssue[] = [];

  page.on("console", (message) => {
    if (message.type() !== "error") return;
    const text = message.text();
    // See RESOURCE_STATUS_NOTICE: covered by watchResponses, with the URL.
    if (RESOURCE_STATUS_NOTICE.test(text)) return;
    issues.push({ kind: "console", text });
  });

  page.on("pageerror", (error) => {
    issues.push({ kind: "pageerror", text: error.message });
  });

  return issues;
}

/**
 * A server error, or a 4xx the application did not ask for.
 *
 * A 5xx is always a defect. A 4xx is a defect unless the endpoint answers it
 * on purpose for this account (see EXPECTED_PROBES), because a request the UI
 * makes that the server rejects is a broken screen even when the browser
 * survives it.
 */
function watchResponses(page: Page): string[] {
  const failures: string[] = [];

  page.on("response", (response) => {
    const status = response.status();
    if (status < 400) return;
    const url = response.url();
    if (!/\/api\/v1\//.test(url)) return;
    if (status < 500 && EXPECTED_PROBES.some((pattern) => pattern.test(url))) return;
    failures.push(`${status} ${response.request().method()} ${url}`);
  });

  return failures;
}

async function signIn(
  page: Page,
  user: { email: string; password: string } = USERS.admin,
) {
  await page.goto(app("/login"));
  await page.getByLabel(/email/i).fill(user.email);
  await page.getByLabel(/password/i).fill(user.password);
  await page.getByRole("button", { name: /sign in/i }).click();
  await page.waitForURL(new RegExp(`/${LOCALE}/app(\\b|/|$)`), { timeout: 30_000 });
  await expect(page.locator("header .scu-me").first()).toBeVisible({ timeout: 20_000 });
}

/**
 * Everything that can leave the document deaf to input.
 *
 * A modal layer that unmounts before its close animation finishes is the
 * classic way a page ends up unclickable with no visible overlay: React Remove
 * Scroll's `pointer-events: none` on `<body>` outlives the menu that set it.
 */
async function overlayState(page: Page) {
  return page.evaluate(() => {
    const body = document.body;
    return {
      inlinePointerEvents: body.style.pointerEvents,
      computedPointerEvents: getComputedStyle(body).pointerEvents,
      scrollLocked: body.hasAttribute("data-scroll-locked"),
      ariaHiddenLayers: document.querySelectorAll("[data-aria-hidden]").length,
      openOverlays: document.querySelectorAll(
        '[role="dialog"][data-state="open"], [data-radix-menu-content][data-state="open"]',
      ).length,
      lockedOverflow: getComputedStyle(document.documentElement).overflowY,
    };
  });
}

async function expectResponsive(page: Page) {
  const state = await overlayState(page);

  expect(state.inlinePointerEvents, "<body> must not keep pointer-events: none").not.toBe(
    "none",
  );
  expect(state.computedPointerEvents, "clicks must reach the document").not.toBe("none");
  expect(state.scrollLocked, "the scroll lock must be released").toBe(false);
  expect(state.ariaHiddenLayers, "the page must not stay aria-hidden").toBe(0);
  expect(state.openOverlays, "no overlay may stay open").toBe(0);
  expect(state.lockedOverflow, "document scrolling must be restored").not.toBe("hidden");
}

/**
 * The decisive proof of interactivity: a real navigation click.
 *
 * A stranded overlay swallows the pointerdown and the URL never changes, so
 * this fails exactly when the reported symptom occurs.
 */
async function expectNavigationWorks(page: Page, linkName: string, urlPattern: RegExp) {
  const nav = page.getByRole("navigation", { name: "Main navigation" }).first();
  await nav.getByRole("link", { name: linkName }).first().click();
  await page.waitForURL(urlPattern, { timeout: 20_000 });
}

/** Close an overlay with the keyboard, the path a keyboard user takes. */
async function closeWithEscape(page: Page, locator: ReturnType<Page["locator"]>) {
  await page.keyboard.press("Escape");
  await expect(locator).toHaveCount(0);
}

test.describe("interaction reliability", () => {
  test("repeated overlay use never strands the shell", async ({ page }) => {
    await signIn(page);
    const issues = watchRuntime(page);
    const failures = watchResponses(page);

    // The "More" dropdown, opened and closed five times in a row.
    for (let cycle = 0; cycle < 5; cycle += 1) {
      await page.getByRole("button", { name: "More" }).click();
      await expect(page.getByRole("menu")).toBeVisible();
      await closeWithEscape(page, page.getByRole("menu"));
    }
    await expectResponsive(page);

    // The command palette, opened by keyboard and dismissed by keyboard.
    for (let cycle = 0; cycle < 5; cycle += 1) {
      await page.keyboard.press("ControlOrMeta+k");
      await expect(page.getByRole("dialog")).toBeVisible();
      await closeWithEscape(page, page.getByRole("dialog"));
    }
    await expectResponsive(page);

    // The account menu — the one the auth suite documents as racy because the
    // notification poll re-renders the header underneath it.
    for (let cycle = 0; cycle < 5; cycle += 1) {
      await page.locator("header .scu-me").first().click();
      await expect(page.getByRole("menuitem", { name: /sign out/i })).toBeVisible();
      await closeWithEscape(page, page.getByRole("menuitem", { name: /sign out/i }));
    }
    await expectResponsive(page);

    // Fifteen overlay cycles later the shell must still navigate.
    await expectNavigationWorks(page, "Students", /\/app\/students/);
    await expect(page.getByRole("heading", { name: /student directory/i }).first()).toBeVisible(
      { timeout: 20_000 },
    );

    expect(issues, "cycling overlays must not raise a runtime error").toEqual([]);
    expect(failures, "cycling overlays must not fail an API request").toEqual([]);
  });

  test("directory controls respond on repeat without a reload", async ({ page }) => {
    await signIn(page);
    const issues = watchRuntime(page);
    const failures = watchResponses(page);

    await page.goto(app("/app/students"));
    await expect(page.getByRole("heading", { name: /student directory/i }).first()).toBeVisible({
      timeout: 20_000,
    });

    const rows = page.locator("main table tbody tr");
    await expect(rows.first()).toBeVisible({ timeout: 20_000 });

    // Search, then clear it. Both directions must settle on a rendered table.
    //
    // The field is debounced: the term is applied 300 ms after the last
    // keystroke, and applying a term deliberately returns the list to page 1.
    // Waiting for the response that carries the term — instead of a fixed
    // sleep — is what keeps the pagination step below from racing a pending
    // reset and landing back on page 1 after the user has already moved on.
    const search = page.getByRole("searchbox").first();
    const filtered = page.waitForResponse(
      (response) =>
        /\/api\/v1\/students\//.test(response.url()) &&
        response.request().method() === "GET" &&
        response.url().includes("search=Al-Sayed"),
    );
    await search.fill("Al-Sayed");
    await filtered;
    await expect(page.getByRole("link", { name: /Al-Sayed/i }).first()).toBeVisible({
      timeout: 20_000,
    });

    const unfiltered = page.waitForResponse(
      (response) =>
        /\/api\/v1\/students\//.test(response.url()) &&
        response.request().method() === "GET" &&
        !response.url().includes("search="),
    );
    await search.fill("");
    await unfiltered;
    await expect(rows.first()).toBeVisible({ timeout: 20_000 });

    // Pagination forward and back.
    const next = page.getByRole("button", { name: "Next" }).first();
    if (await next.isEnabled()) {
      await next.click();
      await expect(page.getByRole("button", { name: "Previous" }).first()).toBeEnabled({
        timeout: 20_000,
      });
      await page.getByRole("button", { name: "Previous" }).first().click();
      await expect(rows.first()).toBeVisible({ timeout: 20_000 });
    }

    // A dialog opened and cancelled three times. The onboarding dialog is
    // mounted conditionally on its open flag, so cancelling unmounts it while
    // Radix still considers it open — the exact teardown path that can strand
    // the body's pointer-events.
    for (let cycle = 0; cycle < 3; cycle += 1) {
      await page.getByRole("button", { name: "Add student" }).first().click();
      await expect(page.getByRole("dialog")).toBeVisible();
      await page.getByRole("button", { name: "Cancel" }).first().click();
      await expect(page.getByRole("dialog")).toHaveCount(0);
      await expectResponsive(page);
    }

    // ...and the page still works after the dialog churn.
    await expectNavigationWorks(page, "Housing", /\/app\/housing/);

    expect(issues, "directory interaction raised a runtime error").toEqual([]);
    expect(failures, "directory interaction failed an API request").toEqual([]);
  });

  test("switching locale keeps the interface interactive and RTL correct", async ({ page }) => {
    await signIn(page);
    const issues = watchRuntime(page);
    const failures = watchResponses(page);

    const switcher = page.locator("header .scu-lang select").first();
    await expect(switcher).toBeVisible();

    for (const locale of ["zh", "fr", "ar", "ru", "en"] as const) {
      await switcher.selectOption(locale);
      await page.waitForURL(new RegExp(`/${locale}/app`), { timeout: 20_000 });
      await expect(page.locator("html")).toHaveAttribute(
        "dir",
        locale === "ar" ? "rtl" : "ltr",
      );
      await expect(page.locator("main")).toBeVisible();
      await expectResponsive(page);
      // A full page load in the new locale must render, not just redirect.
      await page.reload();
      await expect(page.locator("header .scu-me").first()).toBeVisible({ timeout: 20_000 });
    }

    // Back in English, the shell is still clickable with the same locator.
    await expectNavigationWorks(page, "Students", /\/app\/students/);
    expect(issues, "locale switching raised a runtime error").toEqual([]);
    expect(failures, "locale switching failed an API request").toEqual([]);
  });

  test("primary routes render without an uncaught runtime error", async ({ page }) => {
    await signIn(page);

    const routes = [
      "/app",
      "/app/students",
      "/app/academics",
      "/app/academics/calendar",
      "/app/academics/import",
      "/app/attendance",
      "/app/audit",
      "/app/documents",
      "/app/examinations",
      "/app/housing",
      "/app/immigration",
      "/app/notifications",
      "/app/profile",
      "/app/reports",
      "/app/settings",
      "/app/support",
      "/app/timetable",
      "/app/accounts",
      "/app/admissions/verification",
      "/app/admissions/commencement",
      "/app/announcements",
    ];

    const findings: string[] = [];

    for (const route of routes) {
      const issues = watchRuntime(page);
      const failures = watchResponses(page);
      await page.goto(app(route));
      // The shell renders for every protected route; wait for it rather than a
      // network idle that a polling badge can defer indefinitely.
      await expect(page.locator("main")).toBeVisible({ timeout: 30_000 });
      await page.waitForLoadState("load");
      for (const issue of issues) {
        findings.push(`${route}: [${issue.kind}] ${issue.text}`);
      }
      for (const failure of failures) {
        findings.push(`${route}: [request] ${failure}`);
      }
    }

    expect(findings, "a route raised an uncaught error or failed a request").toEqual([]);
  });

  test("every locale renders the modules interactively, including Arabic RTL", async ({
    page,
  }) => {
    await signIn(page);

    // One representative surface per module family, loaded in each locale. The
    // point is not translation coverage (that is `i18n.spec.ts`); it is that a
    // localized route reaches the same working screen — same shell, same
    // direction, no runtime error — in all five languages.
    const routes = [
      "/app",
      "/app/students",
      "/app/academics",
      "/app/housing",
      "/app/immigration",
      "/app/support",
      "/app/settings",
    ];

    const findings: string[] = [];

    for (const locale of ["en", "zh", "fr", "ar", "ru"] as const) {
      for (const route of routes) {
        const issues = watchRuntime(page);
        const failures = watchResponses(page);
        await page.goto(`/${locale}${route}`);
        await expect(page.locator("main")).toBeVisible({ timeout: 30_000 });
        await expect(page.locator("html")).toHaveAttribute(
          "dir",
          locale === "ar" ? "rtl" : "ltr",
        );
        // The shell's own controls must be present, not just the content area.
        await expect(page.locator("header .scu-me").first()).toBeVisible({
          timeout: 20_000,
        });
        for (const issue of issues) {
          findings.push(`${locale}${route}: [${issue.kind}] ${issue.text}`);
        }
        for (const failure of failures) {
          findings.push(`${locale}${route}: [request] ${failure}`);
        }
      }
    }

    expect(findings, "a localized route raised an uncaught error").toEqual([]);
  });

  test("an API failure leaves the interface recoverable", async ({ page, context }) => {
    await signIn(page);

    // Every API call fails at the transport layer.
    await context.route("**/api/v1/**", (route) => route.abort("failed"));
    await page.goto(app("/app/students"));

    // The failure is stated and the page offers a retry instead of hanging.
    await expect(page.getByRole("button", { name: /try again/i }).first()).toBeVisible({
      timeout: 30_000,
    });

    // Restoring the network and retrying must recover without a reload.
    //
    // Two layers can be showing a retry: the auth guard (its session probe
    // failed too) and the table itself. Each retry is a separate step, so the
    // block is retried until the table appears rather than assuming one click
    // fixes both.
    await context.unroute("**/api/v1/**");
    await expect(async () => {
      const retry = page.getByRole("button", { name: /try again/i }).first();
      if (await retry.isVisible().catch(() => false)) {
        await retry.click();
      }
      await expect(page.locator("main table tbody tr").first()).toBeVisible({
        timeout: 5_000,
      });
    }).toPass({ timeout: 45_000 });

    await expectResponsive(page);
  });
});
