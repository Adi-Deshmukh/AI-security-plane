import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import DashboardPage from "@/app/(app)/page";
import { jsonResponse, renderWithClient } from "@/test-utils";

import { overview } from "./fixtures";
import { RepositoriesEmpty } from "./repositories-empty";

function stubApi() {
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
      return Promise.reject(new Error(`unexpected ${path}`));
    }),
  );
}

describe("Dashboard", () => {
  it("renders Configuration first, then System health, then the repositories empty state", async () => {
    stubApi();
    renderWithClient(<DashboardPage />);
    await screen.findByText("GitHub token");
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(headings).toEqual(["Configuration", "System health", "No repositories yet"]);
  });

  it("shows no fake numbers or charts", async () => {
    stubApi();
    const { container } = renderWithClient(<DashboardPage />);
    await screen.findByText("GitHub token");
    expect(container.querySelector("svg[class*='recharts'], canvas")).toBeNull();
  });
});

describe("RepositoriesEmpty", () => {
  it("is an honest empty state with no call to action", () => {
    renderWithClient(<RepositoriesEmpty />);
    expect(screen.getByRole("heading", { level: 2, name: "No repositories yet" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "Connecting GitHub repositories arrives in Phase 2. Save a GitHub token in Settings now so it's ready.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByRole("link")).toBeNull();
  });
});
