import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderWithClient } from "@/test-utils";

import { ScanHistoryCard } from "./scan-history-card";
import {
  fakeRepositoriesApi,
  sampleAiAnalysis,
  sampleRepo,
  sampleScan,
  sampleScanCounts,
  sampleScanDetail,
} from "./test-api";

describe("ScanHistoryCard", () => {
  it("shows AI provenance or the explicit did-not-run notice per row (quick task 261209-0o7)", async () => {
    const repo = sampleRepo();
    const notConfiguredNotice = "AI analysis did not run: no AI provider or API key is configured.";
    const authNotice = "AI provider rejected the API key; remaining files were not analyzed by AI.";
    const sRan = sampleScan({
      id: "scan-ai-ran",
      repository_id: repo.id,
      ai_analysis: sampleAiAnalysis({ provider: "openai", model: "gpt-x", files_analyzed: 12 }),
    });
    const sNone = sampleScan({
      id: "scan-ai-none",
      repository_id: repo.id,
      ai_analysis: sampleAiAnalysis({
        status: "not_configured",
        provider: null,
        model: null,
        prompt_version: null,
        files_analyzed: 0,
        notices: [notConfiguredNotice],
      }),
    });
    const sAuth = sampleScan({
      id: "scan-ai-auth",
      repository_id: repo.id,
      counts: sampleScanCounts({ error_count: 4 }),
      ai_analysis: sampleAiAnalysis({
        status: "auth_failed",
        files_analyzed: 0,
        files_failed: 4,
        notices: [authNotice],
      }),
    });
    fakeRepositoriesApi({ initialRepos: [repo], initialScans: [sRan, sNone, sAuth] });
    renderWithClient(<ScanHistoryCard repositoryId={repo.id} />);

    const ranRow = await screen.findByTestId("scan-row-scan-ai-ran");
    expect(within(ranRow).getByText("Completed")).toBeInTheDocument();
    expect(within(ranRow).getByText("AI analysis: openai/gpt-x, 12 files")).toBeInTheDocument();

    const noneRow = screen.getByTestId("scan-row-scan-ai-none");
    expect(within(noneRow).getByText("Completed with errors")).toBeInTheDocument();
    expect(within(noneRow).getByText(notConfiguredNotice)).toBeInTheDocument();
    expect(within(noneRow).queryByText("Completed")).toBeNull();

    const authRow = screen.getByTestId("scan-row-scan-ai-auth");
    expect(within(authRow).getByText("Completed with errors")).toBeInTheDocument();
    expect(within(authRow).getByText(authNotice)).toBeInTheDocument();
  });

  it("renders empty state when a repository has no scans", async () => {
    const repo = sampleRepo();
    fakeRepositoriesApi({ initialRepos: [repo], initialScans: [] });
    renderWithClient(<ScanHistoryCard repositoryId={repo.id} />);

    expect(await screen.findByText("No scans yet")).toBeInTheDocument();
    expect(screen.getByText("Run a full scan to establish a baseline.")).toBeInTheDocument();
    expect(
      screen.getByText(
        /Hybrid scanner: AI analysis \(aiscp-llm\) \+ pattern rules \(aiscp-pattern-rules 1\.0\.0\)/,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Regex pattern rules/)).toBeNull();
    expect(screen.queryByText(/SAST/i)).toBeNull();
  });

  it("displays honest outcomes for completed, fallback, failed, cancelled and completed-with-errors rows", async () => {
    const repo = sampleRepo();
    const sCompleted = sampleScan({
      id: "scan-ok",
      repository_id: repo.id,
      requested_mode: "incremental",
      mode: "full",
      fallback_reason: "Previous commit is no longer reachable.",
      status: "completed",
      commit_sha: "abcdef1234567890abcdef1234567890abcdef12",
      duration_seconds: 14,
      counts: sampleScanCounts({ critical: 1, high: 2, medium: 3, low: 4, info: 5, new: 2, fixed: 1 }),
    });
    const sErrors = sampleScan({
      id: "scan-err",
      repository_id: repo.id,
      status: "completed",
      counts: sampleScanCounts({ error_count: 2 }),
    });
    const sFailed = sampleScan({
      id: "scan-fail",
      repository_id: repo.id,
      status: "failed",
      commit_sha: null,
      duration_seconds: null,
      failure_code: "scan_timeout",
      failure_reason: "Scan timed out.",
      counts: null,
    });
    const sCancelled = sampleScan({
      id: "scan-can",
      repository_id: repo.id,
      status: "cancelled",
      duration_seconds: null,
      cancelled_by_email: "alice@example.com",
      finished_at: "2026-12-08T12:10:00Z",
      counts: null,
    });
    const sRunning = sampleScan({
      id: "scan-run",
      repository_id: repo.id,
      status: "running",
      duration_seconds: null,
      cancel_requested_at: "2026-12-08T12:04:00Z",
      counts: null,
    });

    const api = fakeRepositoriesApi({
      initialRepos: [repo],
      initialScans: [sCompleted, sErrors, sFailed, sCancelled, sRunning],
      scanDetails: {
        "scan-err": sampleScanDetail({
          ...sErrors,
          file_errors: [
            { code: "decode_error", file_path: "src/bin/data.py", message: "Non-UTF-8 content." },
            { code: "read_error", file_path: "src/<img onerror=1>.js", message: "Unreadable file." },
          ],
        }),
      },
      scansNextBefore: "cursor-2",
      scansMorePages: {
        "cursor-2": {
          items: [
            sampleScan({
              id: "scan-older",
              repository_id: repo.id,
              status: "completed",
              counts: sampleScanCounts({ critical: 0, high: 0, medium: 0, low: 0, info: 0 }),
            }),
          ],
          next_before: null,
        },
      },
    });

    renderWithClient(<ScanHistoryCard repositoryId={repo.id} />);

    // Completed fallback row
    const okRow = await screen.findByTestId("scan-row-scan-ok");
    expect(within(okRow).getByText("Incremental → Full")).toBeInTheDocument();
    expect(within(okRow).getByText("Previous commit is no longer reachable.")).toBeInTheDocument();
    expect(within(okRow).getByText("abcdef1")).toHaveAttribute(
      "title",
      "abcdef1234567890abcdef1234567890abcdef12",
    );
    expect(within(okRow).getByText("14s")).toBeInTheDocument();
    expect(within(okRow).getByText("Critical 1")).toBeInTheDocument();
    expect(within(okRow).getByText("High 2")).toBeInTheDocument();
    expect(within(okRow).getByText("+2 new / 1 fixed")).toBeInTheDocument();
    const findingsLink = within(okRow).getByRole("link", { name: "View new findings" });
    expect(findingsLink).toHaveAttribute(
      "href",
      `/findings?repository_id=${encodeURIComponent(repo.id)}&new_in_scan=scan-ok`,
    );
    expect(within(okRow).getByRole("link", { name: "Report (JSON)" })).toHaveAttribute(
      "href",
      "/api/v1/scans/scan-ok/report?format=json",
    );
    expect(within(okRow).getByRole("link", { name: "Report (Markdown)" })).toHaveAttribute(
      "href",
      "/api/v1/scans/scan-ok/report?format=markdown",
    );

    // Failed row: em-dash counts + failure reason, never 0 findings
    const failRow = screen.getByTestId("scan-row-scan-fail");
    expect(within(failRow).getByText("Failed")).toBeInTheDocument();
    expect(within(failRow).getByText("Scan timed out.")).toBeInTheDocument();
    expect(within(failRow).queryByText("Critical 0")).toBeNull();
    expect(within(failRow).queryByRole("link", { name: "View new findings" })).toBeNull();

    // Cancelled row: Cancelled badge, email+time detail, report links kept, no findings link
    const canRow = screen.getByTestId("scan-row-scan-can");
    expect(within(canRow).getByText("Cancelled")).toBeInTheDocument();
    expect(within(canRow).getByText(/Cancelled by alice@example\.com at/)).toBeInTheDocument();
    expect(within(canRow).queryByRole("link", { name: "View new findings" })).toBeNull();
    expect(within(canRow).getByRole("link", { name: "Report (JSON)" })).toBeInTheDocument();

    // Running row with cancel_requested_at -> Cancelling… button & badge
    const runRow = screen.getByTestId("scan-row-scan-run");
    expect(within(runRow).getByRole("button", { name: "Cancelling…" })).toBeDisabled();

    // Completed with errors -> expand file errors (rendered safely as text)
    const errRow = screen.getByTestId("scan-row-scan-err");
    expect(within(errRow).getByText("Completed with errors")).toBeInTheDocument();
    expect(within(errRow).getByText("2 files had errors")).toBeInTheDocument();
    await userEvent.click(within(errRow).getByRole("button", { name: "File errors (2)" }));
    const errorsPanel = await screen.findByTestId("scan-errors-row-scan-err");
    expect(await within(errorsPanel).findByText("src/bin/data.py")).toBeInTheDocument();
    expect(within(errorsPanel).getByText("src/<img onerror=1>.js")).toBeInTheDocument();
    expect(within(errorsPanel).getByText("Unreadable file.")).toBeInTheDocument();

    // Pagination: Load more fetches next_before then hides button once null
    const loadMoreBtn = screen.getByRole("button", { name: "Load more" });
    await userEvent.click(loadMoreBtn);
    await screen.findByTestId("scan-row-scan-older");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Load more" })).toBeNull());
    expect(api.calls.some((c) => c.query.includes("before=cursor-2"))).toBe(true);
  });

  it("stops polling once all active scans become terminal", async () => {
    const repo = sampleRepo({ last_scan_status: "running" });
    const api = fakeRepositoriesApi({
      initialRepos: [repo],
      initialScans: [sampleScan({ id: "s1", repository_id: repo.id, status: "running", counts: null })],
    });
    renderWithClient(<ScanHistoryCard repositoryId={repo.id} />);

    await screen.findByTestId("scan-row-s1");
    expect(screen.getByText("Running")).toBeInTheDocument();

    api.setScans([sampleScan({ id: "s1", repository_id: repo.id, status: "cancelled", counts: null })]);
    await waitFor(
      () => {
        expect(screen.getByText("Cancelled")).toBeInTheDocument();
      },
      { timeout: 3500 },
    );

    const callsAfterCancelled = api.calls.length;
    await new Promise((r) => setTimeout(r, 2300));
    expect(api.calls.length).toBe(callsAfterCancelled);
  });
});
