import { randomBytes } from "node:crypto";

import { expect, test, type Page, type Response } from "@playwright/test";

/**
 * D-35 walking-skeleton E2E: real browser -> Next.js (/api rewrite) -> FastAPI -> PostgreSQL.
 *
 * Credentials come from the environment (generated per run by platform/scripts/e2e.sh).
 * The canary secrets are random per run; the test fails if either canary ever appears in a
 * network response body, in the DOM, or in web storage (D-26, SET-05).
 */

const EMAIL = requiredEnv("AISCP_E2E_EMAIL");
const PASSWORD = requiredEnv("AISCP_E2E_PASSWORD");

function requiredEnv(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} must be set (run platform/scripts/e2e.sh)`);
  return value;
}

const ALPHANUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
function randomToken(length: number): string {
  return Array.from(randomBytes(length), (byte) => ALPHANUM[byte % ALPHANUM.length]).join("");
}

const GITHUB_CANARY = `ghp_${randomToken(36)}`;
const AI_KEY_CANARY = `sk-ant-api03-${randomToken(48)}`;
const CANARIES = [GITHUB_CANARY, AI_KEY_CANARY];

type CapturedBody = { url: string; status: number; body: string };
type UnreadableBody = { url: string; status: number; reason: string };

/** Records every response body the page receives so the canary scan covers all of them. */
function captureResponses(page: Page) {
  const pending: Promise<void>[] = [];
  const bodies: CapturedBody[] = [];
  const unreadable: UnreadableBody[] = [];

  page.on("response", (response: Response) => {
    const status = response.status();
    const url = response.url();
    pending.push(
      response.body().then(
        (buffer) => {
          bodies.push({ url, status, body: buffer.toString("utf8") });
        },
        (error: unknown) => {
          unreadable.push({ url, status, reason: String(error) });
        },
      ),
    );
  });

  return {
    async flush() {
      await Promise.all(pending);
    },
    async settle() {
      await Promise.all(pending);
      return { bodies, unreadable };
    },
  };
}

function expectNoCanary(haystack: string, where: string) {
  for (const canary of CANARIES) {
    expect(haystack.includes(canary), `canary found in ${where}`).toBe(false);
  }
}

/** Submits the login form and returns the HTTP status of the login API call. */
async function login(page: Page, email: string, password: string): Promise<number> {
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(password);
  const [response] = await Promise.all([
    page.waitForResponse(
      (r) => new URL(r.url()).pathname === "/api/v1/auth/login" && r.request().method() === "POST",
    ),
    page.getByRole("button", { name: "Log in" }).click(),
  ]);
  return response.status();
}

function configRow(page: Page, label: string) {
  return page.locator("[data-config-row]").filter({ hasText: label });
}

async function waitForDashboardSettled(page: Page) {
  await expect(configRow(page, "GitHub token")).toBeVisible();
  await expect(page.getByText("Ready", { exact: true })).toBeVisible();
  await expect(page.getByText(/No repositories yet|e2e-owner\/vulnerable-app/)).toBeVisible();
  await expect(page.getByText(/No open findings|\d+ open/).first()).toBeVisible();
}

async function waitForSettingsSettled(page: Page) {
  await expect(page.getByLabel("Personal access token")).toBeVisible();
  await expect(page.getByRole("button", { name: "Save scanning preferences" })).toBeVisible();
}

test("login, settings round trip with DOM canary, logout and lockout", async ({ page }) => {
  const responses = captureResponses(page);

  // --- Unauthenticated visit to / redirects to the public site -----------------------------
  await page.goto("/");
  await expect(page).toHaveURL(/\/product$/);

  // --- Unauthenticated visit to a protected page redirects to /login -------------------------
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login\?next=%2Fsettings$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();

  // --- Login --------------------------------------------------------------------------------
  expect(await login(page, EMAIL, PASSWORD)).toBe(200);
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
  for (const name of ["Dashboard", "Repositories", "Findings", "Pipelines", "Settings"]) {
    await expect(page.getByRole("link", { name: new RegExp(`^${name}`) })).toBeVisible();
  }
  await expect(page.getByRole("heading", { name: "Configuration" })).toBeVisible();

  // Session cookie: HttpOnly and SameSite=Lax, visible to the browser over http://localhost.
  const cookies = await page.context().cookies();
  const session = cookies.find((cookie) => cookie.name === "aiscp_session");
  expect(session, "session cookie present").toBeDefined();
  expect(session?.httpOnly).toBe(true);
  expect(session?.sameSite).toBe("Lax");

  // --- Refresh keeps the session ----------------------------------------------------------
  await waitForDashboardSettled(page);
  await responses.flush();
  await page.reload();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
  await waitForDashboardSettled(page);
  await responses.flush();

  // --- Settings: save canary GitHub token ---------------------------------------------------
  await page.getByRole("link", { name: /^Settings/ }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await waitForSettingsSettled(page);
  const tokenInput = page.getByLabel("Personal access token");
  await tokenInput.fill(GITHUB_CANARY);
  await page.getByRole("button", { name: "Save token" }).click();
  await expect(page.getByRole("button", { name: "Replace token" })).toBeVisible();
  await expect(tokenInput).toHaveValue("");
  await expect(tokenInput).toHaveAttribute("placeholder", "Leave blank to keep the current token");

  // --- Settings: AI provider Anthropic + model + canary key ---------------------------------
  await page.getByRole("combobox", { name: "Provider" }).click();
  await page.getByRole("option", { name: "Anthropic" }).click();
  await page.getByLabel("Model").fill("claude-e2e-model");
  const keyInput = page.getByLabel("API key");
  await keyInput.fill(AI_KEY_CANARY);
  await page.getByRole("button", { name: "Save AI settings" }).click();
  await expect(keyInput).toHaveAttribute("placeholder", "Leave blank to keep the current key");
  await expect(keyInput).toHaveValue("");

  // --- Canary must not appear in the DOM after a reload -------------------------------------
  await waitForSettingsSettled(page);
  await responses.flush();
  await page.reload();
  await expect(page.getByRole("button", { name: "Replace token" })).toBeVisible();
  await waitForSettingsSettled(page);
  await expect(page.getByLabel("Personal access token")).toHaveValue("");
  await expect(page.getByLabel("API key")).toHaveValue("");
  await responses.flush();
  expectNoCanary(await page.content(), "settings page DOM");
  const storage = await page.evaluate(() =>
    JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage } }),
  );
  expectNoCanary(storage, "web storage");

  // --- Dashboard reports both as Configured -------------------------------------------------
  await page.getByRole("link", { name: /^Dashboard/ }).click();
  await expect(page).toHaveURL(/\/$/);
  for (const row of ["GitHub token", "AI provider"]) {
    await expect(configRow(page, row).getByText("Configured", { exact: true })).toBeVisible();
    await expect(configRow(page, row).getByText("Not configured", { exact: true })).toHaveCount(0);
  }
  await expect(configRow(page, "AI provider")).toContainText("claude-e2e-model");
  await expect(page.getByRole("heading", { name: "Open findings", exact: true })).toBeVisible();
  await waitForDashboardSettled(page);
  await responses.flush();
  expectNoCanary(await page.content(), "dashboard DOM");

  // --- Remove the token via the alert dialog ------------------------------------------------
  await page.getByRole("link", { name: /^Settings/ }).click();
  await expect(page).toHaveURL(/\/settings$/);
  const github = page.locator("#github");
  await github.getByRole("button", { name: "Remove", exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "Remove token" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: "Save token" })).toBeVisible();

  // --- Remove the canary AI key too (quick task 261209-0o7) ----------------------------------
  // Scans now call the configured AI provider. Leaving the canary key stored would make the later
  // scans-findings spec send fixture code to a real provider with a fake key.
  const ai = page.locator("#ai");
  await ai.getByRole("button", { name: "Remove", exact: true }).click();
  const aiDialog = page.getByRole("alertdialog");
  await expect(aiDialog).toBeVisible();
  await aiDialog.getByRole("button", { name: "Remove key" }).click();
  await expect(aiDialog).toBeHidden();

  // --- Every response body seen so far is canary-free -----------------------------------------
  const { bodies, unreadable } = await responses.settle();
  const apiBodies = bodies.filter((entry) => new URL(entry.url).pathname.startsWith("/api/"));
  expect(apiBodies.length, "API responses were captured").toBeGreaterThan(0);
  for (const entry of bodies) {
    expectNoCanary(entry.body, `response body of ${entry.url} (${entry.status})`);
  }
  // Redirects carry no body by design; any other unreadable API body is a gap in the scan.
  const unscannedApi = unreadable.filter(
    (entry) =>
      new URL(entry.url).pathname.startsWith("/api/") && (entry.status < 300 || entry.status >= 400),
  );
  expect(unscannedApi, "API responses whose bodies could not be scanned").toEqual([]);

  // --- Logout; protected route redirects to /login ------------------------------------------
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login(\?|$)/);
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login(\?|$)/);

  // --- Five bad passwords lock the account; even the right password is then refused -----------
  for (let attempt = 1; attempt <= 5; attempt += 1) {
    expect(await login(page, EMAIL, `wrong-${randomToken(16)}`), `attempt ${attempt}`).toBe(401);
    await expect(page.getByText("Incorrect email or password.", { exact: false })).toBeVisible();
  }
  expect(await login(page, EMAIL, PASSWORD), "correct password while locked").toBe(429);
  await expect(page.getByText(/Too many failed attempts\. Try again in \d+ minutes?\./)).toBeVisible();
  await expect(page).toHaveURL(/\/login(\?|$)/);
});

test("cookie present but session invalid: the login form stays reachable (FE-CR-01)", async ({
  page,
  baseURL,
}) => {
  // A cookie the backend does not recognise (expired, revoked, or from a reset database).
  await page.context().addCookies([
    { name: "aiscp_session", value: `dead-${randomToken(32)}`, url: baseURL ?? "http://localhost:3000" },
  ]);
  let navigations = 0;
  page.on("framenavigated", (frame) => {
    if (frame === page.mainFrame()) navigations += 1;
  });

  await page.goto("/settings");

  await expect(page).toHaveURL(/\/login\?/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  // The backend's 401 cleared the dead cookie.
  const cookies = await page.context().cookies();
  expect(cookies.find((cookie) => cookie.name === "aiscp_session")).toBeUndefined();

  // No redirect loop: the page settles on the form.
  const settled = navigations;
  await page.waitForTimeout(2_000);
  expect(navigations).toBe(settled);
  await expect(page).toHaveURL(/\/login\?/);
  await expect(page.getByLabel("Email")).toBeVisible();
});
