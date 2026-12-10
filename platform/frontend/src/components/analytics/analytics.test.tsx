import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AnalyticsOverviewOut } from "@/lib/api/analytics";
import { jsonResponse, problemResponse, renderWithClient } from "@/test-utils";

import { AnalyticsView } from "./analytics-view";
import { emptyOverview, sampleOverview } from "./fixtures";

const replace = vi.fn();
let currentSearch = "";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(currentSearch),
}));

function stubApi(respond: (url: URL) => Response) {
  const fetchMock = vi.fn(async (request: Request) =>
    respond(new URL(request.url)),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function overviewApi(body: AnalyticsOverviewOut) {
  return stubApi((url) =>
    url.pathname === "/api/v1/analytics/overview"
      ? jsonResponse(body)
      : problemResponse(404),
  );
}

function tile(label: string): HTMLElement {
  return screen
    .getByText(label)
    .closest("[data-testid='metric-tile']") as HTMLElement;
}

describe("AnalyticsView", () => {
  beforeEach(() => {
    replace.mockReset();
    currentSearch = "";
  });
  afterEach(() => vi.unstubAllGlobals());

  it("shows tiles with deltas against the previous period", async () => {
    overviewApi(sampleOverview());
    renderWithClient(<AnalyticsView />);
    await screen.findByText("Scans completed");
    expect(tile("Scans completed")).toHaveTextContent("42");
    expect(tile("Scans completed")).toHaveTextContent(
      "+12 vs previous 90 days",
    );
    expect(tile("Findings fixed")).toHaveTextContent(
      "No change vs previous 90 days",
    );
    expect(tile("Median scan time")).toHaveTextContent("1m 35s");
    expect(tile("Median scan time")).toHaveTextContent(
      "-15s vs previous 90 days",
    );
    expect(
      screen.getByText(
        "Verdicts from static checks. No sandbox validation was run.",
      ),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("img").length).toBeGreaterThan(2);
  });

  it("shows a dash for a null median", async () => {
    overviewApi(emptyOverview(90));
    renderWithClient(<AnalyticsView />);
    await screen.findByText("Median scan time");
    expect(tile("Median scan time")).toHaveTextContent("—");
    expect(tile("Median scan time")).toHaveTextContent("No completed scans");
  });

  it("renders honest empty states and no scan charts when the period has no scans", async () => {
    overviewApi(emptyOverview(90));
    renderWithClient(<AnalyticsView />);
    const empties = await screen.findAllByText(
      /No scans in the last 90 days\. Run a scan from/,
    );
    expect(empties.length).toBeGreaterThanOrEqual(3);
    for (const link of screen.getAllByRole("link", { name: "Repositories" })) {
      expect(link).toHaveAttribute("href", "/repositories");
    }
    expect(
      screen.queryByRole("img", { name: /New and fixed findings/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("img", { name: /Scan activity/ }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("img", { name: /Scan duration/ }),
    ).not.toBeInTheDocument();
    expect(screen.getAllByText("No open findings.")).toHaveLength(2);
    expect(tile("Scans completed")).toHaveTextContent("0");
  });

  it("switches the range through the URL and refetches", async () => {
    const fetchMock = stubApi((url) =>
      jsonResponse(emptyOverview(Number(url.searchParams.get("days") ?? 90))),
    );
    const user = userEvent.setup();
    renderWithClient(<AnalyticsView />);
    await screen.findByText("Scans completed");
    const group = screen.getByRole("group", { name: "Time range" });
    expect(
      within(group).getByRole("button", { name: "90 days" }),
    ).toHaveAttribute("aria-pressed", "true");
    await user.click(within(group).getByRole("button", { name: "30 days" }));
    expect(replace).toHaveBeenCalledWith("/analytics?days=30");
    await waitFor(() => {
      const urls = fetchMock.mock.calls.map(([r]) => (r as Request).url);
      expect(
        urls.some((u) => u.includes("/api/v1/analytics/overview?days=30")),
      ).toBe(true);
    });
  });

  it("falls back to 90 days for an invalid ?days=", async () => {
    currentSearch = "days=7";
    const fetchMock = overviewApi(emptyOverview(90));
    renderWithClient(<AnalyticsView />);
    await screen.findByText("Scans completed");
    const url = (fetchMock.mock.calls[0][0] as Request).url;
    expect(url).toContain("days=90");
  });

  it("shows only the error state when the API fails", async () => {
    stubApi(() => problemResponse(500));
    renderWithClient(<AnalyticsView />);
    await screen.findByRole("button", { name: /retry/i });
    expect(screen.queryByText("Scans completed")).not.toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });
});
