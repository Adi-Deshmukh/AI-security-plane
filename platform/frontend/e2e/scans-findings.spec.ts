import { expect, test, type Page } from "@playwright/test";

import { advanceFixtureRepo, getFixtureRepositoryId, requiredFixtureEnv } from "./fixture-repo";

const EMAIL = requiredFixtureEnv("AISCP_E2E_EMAIL");
const PASSWORD = requiredFixtureEnv("AISCP_E2E_PASSWORD");
const SECRET_CANARY = "AKIAE2ECANARY0000001";

async function login(page: Page, email: string, password: string): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  const [res] = await Promise.all([
    page.waitForResponse(
      (r) => new URL(r.url()).pathname === "/api/v1/auth/login" && r.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Log in" }).click(),
  ]);
  expect(res.status()).toBe(200);
  await expect(page).toHaveURL(/\/$/);
}

test("full scan, cancel flow, findings triage, secret canary isolation, and incremental scan", async ({
  page,
}) => {
  test.setTimeout(180_000);
  const repoId = getFixtureRepositoryId();

  await login(page, EMAIL, PASSWORD);

  // (0) Revised D-02: Cancel an active scan through the UI
  await page.goto(`/repositories/${repoId}`);
  await expect(page.getByRole("heading", { level: 1, name: "e2e-owner/vulnerable-app" })).toBeVisible();

  await page.getByRole("button", { name: /Run scan/ }).click();
  await page.getByRole("menuitem", { name: /Full scan/ }).click();

  await expect(page.getByText(/Pending|Running/).first()).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: "Cancel scan" }).first().click();
  const cancelDialog = page.getByRole("alertdialog");
  await expect(cancelDialog).toBeVisible();
  await cancelDialog.getByRole("button", { name: "Confirm cancel" }).click();

  const cancelledRow = page.locator('[data-testid^="scan-row-"]').first();
  await expect(cancelledRow.getByText("Cancelled", { exact: true })).toBeVisible({
    timeout: 30_000,
  });
  await expect(cancelledRow).toContainText(`Cancelled by ${EMAIL}`);
  await expect(cancelledRow).not.toContainText("0 findings");
  await expect(cancelledRow).not.toContainText("Critical 0");

  const cancelledTestId = await cancelledRow.getAttribute("data-testid");
  expect(cancelledTestId).toBeTruthy();
  const cancelledScanId = (cancelledTestId ?? "").replace(/^scan-row-/, "");
  const cancelCheckRes = await page.request.get(`/api/v1/scans/${cancelledScanId}`);
  expect(cancelCheckRes.status()).toBe(200);
  const cancelCheckJson = (await cancelCheckRes.json()) as { status: string; counts: unknown };
  expect(cancelCheckJson.status).toBe("cancelled");
  expect(cancelCheckJson.counts).toBeNull();

  // (1) Trigger full scan from /repositories list and wait for completion
  await page.goto("/repositories");
  const repoRow = page.getByTestId(`repository-row-${repoId}`);
  await expect(repoRow).toBeVisible();
  await repoRow.getByRole("button", { name: /Run scan/ }).click();
  await page.getByRole("menuitem", { name: /Full scan/ }).click();
  await expect(repoRow.getByText(/Pending|Running/)).toBeVisible({ timeout: 15_000 });
  // Quick task 261209-0o7: the e2e stack has no AI provider configured, so the scan is regex-only
  // and must never look like a clean (AI-analyzed) completion.
  await expect(repoRow.getByText("Completed with errors", { exact: true })).toBeVisible({
    timeout: 90_000,
  });

  // (2) Inspect repository detail scan history -> follow View new findings
  await page.goto(`/repositories/${repoId}`);
  expect(await page.content()).not.toContain(SECRET_CANARY);

  const completedRow = page
    .locator('[data-testid^="scan-row-"]')
    .filter({ hasText: "Completed" })
    .first();
  await expect(completedRow).toContainText("Critical 2");
  await expect(completedRow).toContainText("AI analysis did not run");
  const completedTestId = await completedRow.getAttribute("data-testid");
  const completedScanId = (completedTestId ?? "").replace(/^scan-row-/, "");

  const reportRes = await page.request.get(`/api/v1/scans/${completedScanId}/report?format=json`);
  expect(reportRes.status()).toBe(200);
  expect(await reportRes.text()).not.toContain(SECRET_CANARY);

  await completedRow.getByRole("link", { name: "View new findings" }).click();
  await expect(page).toHaveURL(new RegExp(`/findings\\?.*new_in_scan=${completedScanId}`));

  await expect(page.getByText("INJ-SQL-PY")).toBeVisible();
  await expect(page.getByText("SEC-AWS-KEY")).toBeVisible();
  expect(await page.content()).not.toContain(SECRET_CANARY);

  // (3) Open AWS key finding detail -> [REDACTED] shown, canary absent from DOM/HTML
  await page.getByRole("link", { name: /Hardcoded AWS access key ID/i }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Hardcoded AWS access key ID/i })).toBeVisible();
  await expect(page.locator("pre")).toContainText("[REDACTED]");
  expect(await page.content()).not.toContain(SECRET_CANARY);

  // (4) Ignore SQL injection finding with reason, filter status=ignored, verify reload persistence
  await page.goto(`/findings?new_in_scan=${completedScanId}`);
  await page.getByRole("link", { name: /SQL query interpolation/i }).click();
  await page.getByRole("button", { name: "Ignore finding" }).click();
  const ignoreDialog = page.getByRole("alertdialog");
  await ignoreDialog.getByLabel("Ignore reason").fill("E2E triage ignore verification.");
  await ignoreDialog.getByRole("button", { name: "Confirm ignore" }).click();
  await expect(page.getByText("Ignored", { exact: true }).first()).toBeVisible();

  await page.goto("/findings");
  const statusGroup = page.getByRole("group", { name: "Status filter" });
  await statusGroup.getByRole("button", { name: "Ignored" }).click();
  await expect(page).toHaveURL(/status=ignored/);
  await expect(page.getByText("INJ-SQL-PY")).toBeVisible();
  await page.reload();
  await expect(page).toHaveURL(/status=ignored/);
  await expect(page.getByText("INJ-SQL-PY")).toBeVisible();

  // (5) Advance fixture repo (delete app/settings.py, add app/shell.py) & run incremental scan
  const advanced = advanceFixtureRepo();
  expect(advanced.head_sha).toHaveLength(40);

  await page.goto(`/repositories/${repoId}`);
  await page.getByRole("button", { name: /Run scan/ }).click();
  await page.getByRole("menuitem", { name: /Incremental scan/ }).click();

  await expect(page.getByText(/Pending|Running/).first()).toBeVisible({ timeout: 15_000 });
  const incCompletedRow = page
    .locator('[data-testid^="scan-row-"]')
    .filter({ hasText: "Incremental" })
    .filter({ hasText: "Completed" })
    .first();
  await expect(incCompletedRow).toBeVisible({ timeout: 90_000 });

  // New OS command injection finding
  await incCompletedRow.getByRole("link", { name: "View new findings" }).click();
  await expect(page.getByText("INJ-CMD-PY")).toBeVisible();

  // Removed AWS finding
  await page.goto(`/findings?repository_id=${repoId}&status=removed`);
  await expect(page.getByText("SEC-AWS-KEY")).toBeVisible();
  expect(await page.content()).not.toContain(SECRET_CANARY);

  // (6) Dashboard Open findings card shows non-zero open count (INJ-CMD-PY)
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 2, name: "Open findings" })).toBeVisible();
  await expect(page.getByText("1 open")).toBeVisible();
});
