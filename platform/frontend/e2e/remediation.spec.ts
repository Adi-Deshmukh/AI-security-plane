import { expect, test, type Page } from "@playwright/test";

import { getFixtureRepositoryId, requiredFixtureEnv } from "./fixture-repo";

/**
 * Phase 4 operator journey: propose -> Generating -> Awaiting review -> Accept.
 *
 * The API and worker are real; the worker runs the guarded test-only fake remediation provider
 * (AISCP_REMEDIATION_TEST_FAKE_LLM=true, set by e2e.sh/ps1), so no real AI provider is called.
 * An AI provider + key must still be configured because the worker requires a resolved runtime
 * before it will claim an attempt; a dummy key is set in Settings and removed afterwards.
 */

const EMAIL = requiredFixtureEnv("AISCP_E2E_EMAIL");
const PASSWORD = requiredFixtureEnv("AISCP_E2E_PASSWORD");
const FIXTURE_CANARY = "AKIAE2ECANARY0000001";

interface FindingItem {
  id: string;
  repository_id: string;
  rule_id: string;
  file_path: string;
  status: string;
  scanner: string;
}

async function login(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  const [res] = await Promise.all([
    page.waitForResponse(
      (r) => new URL(r.url()).pathname === "/api/v1/auth/login" && r.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Log in" }).click(),
  ]);
  expect(res.status()).toBe(200);
  await expect(page).toHaveURL(/\/$/);
}

async function configureAiProvider(page: Page): Promise<void> {
  await page.goto("/settings");
  await page.getByRole("combobox", { name: "Provider" }).click();
  await page.getByRole("option", { name: "OpenAI", exact: true }).click();
  await page.getByLabel("Model").fill("e2e-fake-model");
  await page.getByLabel("API key").fill(`sk-e2e-dummy-${Date.now()}`);
  await page.getByRole("button", { name: "Save AI settings" }).click();
  await expect(page.getByLabel("API key")).toHaveAttribute(
    "placeholder",
    "Leave blank to keep the current key",
  );
}

async function removeAiKey(page: Page): Promise<void> {
  await page.goto("/settings");
  const ai = page.locator("#ai");
  await ai.getByRole("button", { name: "Remove", exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Remove key" }).click();
  await expect(dialog).toBeHidden();
}

async function pickOpenFixtureFinding(page: Page, repositoryId: string): Promise<FindingItem> {
  const res = await page.request.get("/api/v1/findings");
  expect(res.status()).toBe(200);
  const body = (await res.json()) as { items: FindingItem[] };
  // Deterministic choice: the OS-command-injection finding in app/shell.py. Replacing its lines
  // with a comment removes the rule match, so the static re-scan can pass.
  const match = body.items.find(
    (item) =>
      item.repository_id === repositoryId &&
      item.status === "open" &&
      item.rule_id === "INJ-CMD-PY" &&
      item.file_path === "app/shell.py",
  );
  if (!match) {
    throw new Error(
      "No open INJ-CMD-PY finding in app/shell.py: run e2e/scans-findings.spec.ts first",
    );
  }
  return match;
}

test("operator proposes, reviews and accepts a fix; the finding stays open", async ({ page }) => {
  test.setTimeout(180_000);
  const repositoryId = getFixtureRepositoryId();
  await login(page);
  await configureAiProvider(page);
  try {
    const finding = await pickOpenFixtureFinding(page, repositoryId);

    await page.goto(`/findings/${finding.id}`);
    await expect(page.getByRole("heading", { name: "AI Fix Proposal" })).toBeVisible();
    await page.getByRole("button", { name: "Propose fix" }).click();

    // The fake provider holds ~4 s, so the running state is observable.
    await expect(page.getByText("Generating", { exact: true })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("Awaiting review", { exact: true })).toBeVisible({
      timeout: 60_000,
    });

    await expect(page.getByText("Static checks only")).toBeVisible();
    await expect(page.getByText(/No sandbox or runtime validation was performed\./)).toBeVisible();
    await expect(page.locator('[aria-label^="Proposed diff for"]')).toBeVisible();
    await expect(page.getByText("Passed", { exact: true })).toHaveCount(3);
    await expect(page.getByText("test-fake / fake-remediation-1")).toBeVisible();

    await page.getByRole("button", { name: "Accept fix" }).click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Accept fix" }).click();

    await expect(page.getByText("Accepted", { exact: true }).first()).toBeVisible({
      timeout: 30_000,
    });
    await expect(page.getByText(/Pull request creation is not available yet\./)).toBeVisible();
    // Acceptance records a review decision only: the finding itself is unchanged.
    await expect(page.getByText("Open", { exact: true }).first()).toBeVisible();
    expect(await page.content()).not.toContain(FIXTURE_CANARY);
  } finally {
    await removeAiKey(page);
  }
});
