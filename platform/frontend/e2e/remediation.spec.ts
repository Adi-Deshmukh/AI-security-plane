import { expect, test, type Page } from "@playwright/test";

import {
  advanceRemediationFixture,
  getFixtureRepositoryId,
  requiredFixtureEnv,
} from "./fixture-repo";

/**
 * Quick 261209-aut journey: a scan finishing automatically generates the fix proposal.
 *
 * The API and workers are real; the remediation worker runs the guarded test-only fake provider
 * (AISCP_REMEDIATION_TEST_FAKE_LLM=true, set by e2e.sh/ps1), so no real AI provider is called
 * for remediation. Auto-queueing requires a configured provider, so Settings gets an
 * openai-compatible provider pointing at 127.0.0.1:9 (nothing listens there): the scan AI stage
 * fails fast locally and keeps the regex findings, and the dummy key is removed afterwards.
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
  await page
    .getByRole("option", { name: "OpenAI-compatible (Ollama, others)", exact: true })
    .click();
  await page.getByLabel("Base URL").fill("http://127.0.0.1:9/v1");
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

async function pickLegacyFinding(page: Page, repositoryId: string): Promise<FindingItem> {
  const res = await page.request.get("/api/v1/findings");
  expect(res.status()).toBe(200);
  const body = (await res.json()) as { items: FindingItem[] };
  // Deterministic choice: the SQL-injection finding in the newly advanced app/legacy.py.
  // Replacing its lines with a comment removes the rule match, so the static re-scan passes.
  const match = body.items.find(
    (item) =>
      item.repository_id === repositoryId &&
      item.status === "open" &&
      item.rule_id === "INJ-SQL-PY" &&
      item.file_path === "app/legacy.py",
  );
  if (!match) {
    throw new Error("No open INJ-SQL-PY finding in app/legacy.py after the incremental scan");
  }
  return match;
}

test("scan completion auto-generates a proposal; operator reviews and accepts it", async ({
  page,
}) => {
  test.setTimeout(240_000);
  const repositoryId = getFixtureRepositoryId();
  await login(page);
  await configureAiProvider(page);
  try {
    const advanced = advanceRemediationFixture();
    expect(advanced.head_sha).toHaveLength(40);

    await page.goto(`/repositories/${repositoryId}`);
    await expect(
      page.getByRole("heading", { level: 1, name: "e2e-owner/vulnerable-app" }),
    ).toBeVisible();
    const rowsBefore = page.locator('[data-testid^="scan-row-"]');
    const idsBefore = await rowsBefore.evaluateAll((els) =>
      els.map((el) => el.getAttribute("data-testid")),
    );
    await page.getByRole("button", { name: /Run scan/ }).click();
    await page.getByRole("menuitem", { name: /Incremental scan/ }).click();
    // Wait for THIS scan's row (not the previous spec's completed incremental row).
    await expect
      .poll(
        async () => {
          const ids = await rowsBefore.evaluateAll((els) =>
            els.map((el) => el.getAttribute("data-testid")),
          );
          return ids.some((id) => id !== null && !idsBefore.includes(id));
        },
        { timeout: 90_000 },
      )
      .toBe(true);
    const newRowId = (
      await rowsBefore.evaluateAll((els) =>
        els.map((el) => el.getAttribute("data-testid")),
      )
    ).find((id) => id !== null && !idsBefore.includes(id));
    const completedRow = page
      .locator(`[data-testid="${newRowId}"]`)
      .filter({ hasText: "Completed" });
    await expect(completedRow).toBeVisible({ timeout: 90_000 });

    // No button press: the completed scan queued the proposal itself.
    const finding = await pickLegacyFinding(page, repositoryId);
    await page.goto(`/findings/${finding.id}`);
    await expect(page.getByRole("heading", { name: "AI Fix Proposal" })).toBeVisible();
    expect(await page.getByRole("button", { name: "Propose fix" }).count()).toBe(0);
    await expect(page.getByText(/Generating|Awaiting review/).first()).toBeVisible({
      timeout: 15_000,
    });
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
    await expect(page.getByText(/Create a pull request to put this fix in the code base\./)).toBeVisible();
    // Acceptance records a review decision only: the finding itself is unchanged.
    await expect(page.getByText("Open", { exact: true }).first()).toBeVisible();
    expect(await page.content()).not.toContain(FIXTURE_CANARY);
  } finally {
    await removeAiKey(page);
  }
});
