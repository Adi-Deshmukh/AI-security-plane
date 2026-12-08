import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against an already running stack (Next on :3000 proxying to FastAPI).
 * There is deliberately no `webServer` block: platform/scripts/e2e.sh owns the server
 * lifecycle, the isolated aiscp_e2e database and the generated admin credentials.
 */
export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  forbidOnly: true,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.AISCP_E2E_BASE_URL ?? "http://localhost:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
