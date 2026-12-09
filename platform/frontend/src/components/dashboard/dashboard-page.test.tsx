import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import DashboardPage from "@/app/(app)/page";
import { jsonResponse, renderWithClient } from "@/test-utils";

import { overview } from "./fixtures";
import { RepositoriesCard } from "./repositories-card";

function stubApi(items: unknown[] = []) {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: Request) => {
      const path = new URL(input.url).pathname;
      if (path === "/api/v1/settings") return Promise.resolve(jsonResponse(overview()));
      if (path === "/api/v1/health/live") return Promise.resolve(jsonResponse({ status: "ok" }));
      if (path === "/api/v1/health/ready") {
        return Promise.resolve(
          jsonResponse({ status: "ready", checks: { database: "ok", migrations: "ok" } }),
        );
      }
      if (path === "/api/v1/repositories") {
        return Promise.resolve(jsonResponse({ items, total: items.length }));
      }
      if (path === "/api/v1/findings/summary") {
        return Promise.resolve(
          jsonResponse({
            open_by_severity: { critical: 0, high: 0, medium: 0, low: 0, info: 0 },
            by_status: {},
            repositories_with_open: 0,
          }),
        );
      }
      return Promise.reject(new Error(`unexpected ${path}`));
    }),
  );
}

describe("Dashboard", () => {
  it("renders Configuration first, then System health, then Repositories", async () => {
    stubApi();
    renderWithClient(<DashboardPage />);
    await screen.findByText("GitHub token");
    await screen.findByText("No repositories yet");
    await screen.findByText("No open findings");
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Configuration", "System health", "Repositories", "Open findings"]);
  });

  it("shows no fake numbers or charts", async () => {
    stubApi();
    const { container } = renderWithClient(<DashboardPage />);
    await screen.findByText("GitHub token");
    expect(container.querySelector("svg[class*='recharts'], canvas")).toBeNull();
  });
});

describe("RepositoriesCard", () => {
  it("shows honest empty state with link to /repositories when none connected", async () => {
    stubApi();
    renderWithClient(<RepositoriesCard />);
    await screen.findByRole("heading", { level: 3, name: "No repositories yet" });
    expect(screen.getByRole("link", { name: "Connect repositories" })).toHaveAttribute(
      "href",
      "/repositories",
    );
  });
});
