import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithClient } from "@/test-utils";

import { FindingsView } from "./findings-view";
import { fakeFindingsApi, sampleFinding } from "./test-api";

const replace = vi.fn();
let currentSearch = "";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace }),
  useSearchParams: () => new URLSearchParams(currentSearch),
}));

const SCAN_UUID = "01970000-0000-7000-8000-000000000201";

describe("FindingsView", () => {
  beforeEach(() => {
    replace.mockReset();
    currentSearch = "";
  });

  it("reads URL filters, defaults query to open+reopened when status omitted, and updates URL on filter changes", async () => {
    const f1 = {
      ...sampleFinding({
        id: "f-1",
        rule_id: "INJ-EVAL-PY",
        rule_name: "Dynamic eval call",
        severity: "critical",
        file_path: "src/very/long/path/evaluator.py",
        line: 42,
      }),
    };
    const api = fakeFindingsApi({ findings: [f1], total: 30, page: 1, pageSize: 25 });
    const first = renderWithClient(<FindingsView />);

    await waitFor(() => expect(api.calls.some((c) => c.path === "/api/v1/findings")).toBe(true));
    const row = await screen.findByTestId("finding-row-f-1");
    expect(within(row).getByText("Critical")).toBeInTheDocument();
    expect(within(row).getByText("Dynamic eval call")).toBeInTheDocument();
    expect(within(row).getByText("INJ-EVAL-PY")).toBeInTheDocument();
    expect(within(row).getByText("acme/payments-api")).toBeInTheDocument();
    expect(within(row).getByText("src/very/long/path/evaluator.py:42")).toHaveAttribute(
      "title",
      "src/very/long/path/evaluator.py:42",
    );
    expect(within(row).getByRole("link")).toHaveAttribute("href", "/findings/f-1");

    const listCall = api.calls.find((c) => c.path === "/api/v1/findings");
    expect(listCall?.search).toContain("status=open");
    expect(listCall?.search).toContain("status=reopened");

    // Pagination buttons: Previous disabled on page 1, Next enabled when total > pageSize
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    const nextBtn = screen.getByRole("button", { name: "Next" });
    expect(nextBtn).toBeEnabled();
    await userEvent.click(nextBtn);
    expect(replace).toHaveBeenCalledWith("/findings?status=open&status=reopened&page=2");
    first.unmount();

    // Toggling severity updates URL and resets page to 1
    currentSearch = "status=open&page=3";
    renderWithClient(<FindingsView />);
    const sevGroup = screen.getByRole("group", { name: "Severity filter" });
    await userEvent.click(within(sevGroup).getByRole("button", { name: "High" }));
    expect(replace).toHaveBeenLastCalledWith("/findings?severity=high&status=open");
  });

  it("shows dismissible New in scan chip and restricts scanner options to aiscp-pattern-rules", async () => {
    currentSearch = `new_in_scan=${SCAN_UUID}&scanner=aiscp-pattern-rules`;
    fakeFindingsApi({ findings: [] });
    renderWithClient(<FindingsView />);

    expect(await screen.findByText("New in scan 01970000")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear new in scan filter" }));
    expect(replace).toHaveBeenCalledWith("/findings?status=open&status=reopened&scanner=aiscp-pattern-rules");

    // Open scanner select -> only All scanners and aiscp-pattern-rules
    await userEvent.click(screen.getByRole("combobox", { name: "Filter by scanner" }));
    expect(await screen.findByRole("option", { name: "aiscp-pattern-rules" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /semgrep|sast/i })).toBeNull();
  });

  it("renders distinct empty states for zero findings vs restrictive filters and QueryError on failure", async () => {
    fakeFindingsApi({ findings: [], total: 0 });
    const first = renderWithClient(<FindingsView />);
    expect(await screen.findByText("No findings yet")).toBeInTheDocument();
    expect(screen.getByText("Run a scan from Repositories to see results.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Repositories" })).toHaveAttribute(
      "href",
      "/repositories",
    );
    first.unmount();

    currentSearch = "severity=critical";
    fakeFindingsApi({ findings: [], total: 0 });
    const second = renderWithClient(<FindingsView />);
    const emptyHeading = await screen.findByText("No findings match these filters");
    const emptyBox = emptyHeading.closest("div");
    expect(emptyBox).not.toBeNull();
    await userEvent.click(
      within(emptyBox as HTMLElement).getByRole("button", { name: "Clear filters" }),
    );
    expect(replace).toHaveBeenCalledWith("/findings");
    second.unmount();

    fakeFindingsApi({ listError: { status: 500, detail: "Database unavailable." } });
    renderWithClient(<FindingsView />);
    await waitFor(() =>
      expect(
        screen.getByText("Couldn't load findings. Retry, or check that the backend is running."),
      ).toBeInTheDocument(),
    );
  });
});
