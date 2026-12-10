import { expect, test, type Page } from "@playwright/test";

/**
 * Public marketing pages (/product/*): reachable without a session, untouched
 * auth behaviour for `/` and `/login`, no API calls from public pages, and the
 * hero 3D pipeline (with its reduced-motion fallback). The logged-in test
 * needs the credentials e2e.sh generates and skips when they are absent.
 */

const EMAIL = process.env.AISCP_E2E_EMAIL;
const PASSWORD = process.env.AISCP_E2E_PASSWORD;

const HEADLINE = /Secure your code\. Automate the path to remediation\./;

/** Records every API path the page requests, to prove public pages stay offline. */
function trackApiRequests(page: Page): string[] {
  const paths: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/")) paths.push(url.pathname);
  });
  return paths;
}

test("public pages are reachable without a session and make no API calls", async ({ page }) => {
  const apiPaths = trackApiRequests(page);

  await page.goto("/product");
  await expect(page).toHaveURL(/\/product$/);
  await expect(page.getByRole("heading", { name: HEADLINE, level: 1 })).toBeVisible();
  await expect(page.getByRole("link", { name: "Get Started" }).first()).toBeVisible();
  await expect(page.getByRole("link", { name: "Explore the Platform" })).toBeVisible();
  await expect(page.getByText("Fragmented tooling")).toBeVisible();
  await expect(page.getByText("Example data").first()).toBeVisible();

  await page.goto("/product/how-it-works");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("evidence at every step");
  await expect(page.getByText("131 pattern rules, always deterministic")).toBeVisible();

  await page.goto("/product/architecture");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("One control plane");
  await expect(page.getByText("The model proposes; the platform decides")).toBeVisible();

  await page.goto("/product/security-model");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Deterministic control");
  await expect(page.getByText(/not sandbox-validated/)).toBeVisible();

  expect(apiPaths).toEqual([]);

  // The root now lands logged-out visitors on the public site...
  await page.goto("/");
  await expect(page).toHaveURL(/\/product$/);

  // ...while protected pages still require the existing login flow.
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login\?next=%2Fsettings$/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("hero renders the scroll-driven 3D commit graph when WebGL is available", async ({
  page,
}) => {
  await page.goto("/product");
  // WebGL in headless Chromium (SwiftShader): the canvas mounts after the
  // lazy three.js chunk loads. Without WebGL the static SVG graph renders
  // instead; either way the hero is not blank and is labelled as example data.
  await expect(page.getByText("Example data").first()).toBeVisible();
  const canvas = page.getByTestId("commit-graph");
  try {
    await expect(canvas).toBeVisible({ timeout: 15_000 });
  } catch {
    await expect(page.getByRole("img", { name: /Commit graph/ })).toBeVisible();
    return;
  }

  // Scrolling through the pinned hero keeps the headline and canvas on
  // screen while the branch draws; the merge is described for screen readers.
  await page.mouse.wheel(0, 900);
  await expect(canvas).toBeVisible();
  await expect(page.getByText("Merge: waits for your click")).toBeAttached();
});

test("reduced motion serves the 2D fallback, never the WebGL scene", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/product");

  await expect(page.getByText("Example data").first()).toBeVisible();
  await expect(page.getByRole("img", { name: /Commit graph/ })).toBeVisible();
  await expect(page.locator("canvas")).toHaveCount(0);
});

test("a dead session cookie does not loop or redirect on public pages", async ({ page }) => {
  await page.goto("/product");
  const host = new URL(page.url()).hostname;
  await page
    .context()
    .addCookies([{ name: "aiscp_session", value: "dead-session", domain: host, path: "/" }]);

  await page.goto("/product/security-model");
  await expect(page).toHaveURL(/\/product\/security-model$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Deterministic control");
});

test("small-screen menu reaches the public pages", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/product");

  await page.getByRole("button", { name: "Open menu" }).click();
  await page
    .getByRole("link", { name: "How it works" })
    .filter({ visible: true })
    .first()
    .click();

  await expect(page).toHaveURL(/\/product\/how-it-works$/);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("evidence at every step");
});

test("logged-in visitors can view public pages, and /login still bounces home", async ({
  page,
}) => {
  test.skip(!EMAIL || !PASSWORD, "requires AISCP_E2E_EMAIL / AISCP_E2E_PASSWORD");

  await page.goto("/login");
  await page.getByLabel("Email").fill(EMAIL as string);
  await page.getByLabel("Password").fill(PASSWORD as string);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page).toHaveURL(/\/$/);

  await page.goto("/product");
  await expect(page.getByRole("heading", { name: HEADLINE, level: 1 })).toBeVisible();

  await page.goto("/login");
  await expect(page).toHaveURL(/\/$/);
});
