import { expect, test } from "@playwright/test";

/**
 * Public-to-app integration (full stack via platform/scripts/e2e.ps1):
 * visitors land on the public site, Sign in / Get started enter the existing
 * login flow, a successful sign-in reaches the existing dashboard at `/`,
 * direct dashboard URLs work, and logout returns to /login.
 * Skips without the e2e.sh-generated credentials.
 */

const EMAIL = process.env.AISCP_E2E_EMAIL;
const PASSWORD = process.env.AISCP_E2E_PASSWORD;

test("public site -> sign in -> dashboard -> logout", async ({ page }) => {
  test.skip(!EMAIL || !PASSWORD, "requires AISCP_E2E_EMAIL / AISCP_E2E_PASSWORD");

  // Logged-out root lands on the public site.
  await page.goto("/");
  await expect(page).toHaveURL(/\/product$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Secure your code");

  // Get started enters the existing login flow.
  await page.getByRole("link", { name: "Get started" }).first().click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();

  await page.getByLabel("Email").fill(EMAIL as string);
  await page.getByLabel("Password").fill(PASSWORD as string);
  await page.getByRole("button", { name: "Log in" }).click();

  // Post-login redirect reaches the existing authenticated dashboard.
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();
  for (const name of ["Dashboard", "Repositories", "Findings", "Pipelines", "Settings"]) {
    await expect(page.getByRole("link", { name: new RegExp(`^${name}`) })).toBeVisible();
  }

  // Direct navigation to existing dashboard URLs still works.
  await page.goto("/repositories");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.goto("/findings");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

  // Logged-in root renders the dashboard directly (no public bounce).
  await page.goto("/");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { name: "Dashboard", level: 1 })).toBeVisible();

  // Logout returns to the login page (existing behaviour, unchanged).
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});
