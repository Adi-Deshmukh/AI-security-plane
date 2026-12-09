import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { createElement, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { sampleRepo } from "@/components/repositories/test-api";
import { ApiError } from "@/lib/api/problem";
import { useRepositories, useRepository } from "@/lib/api/repositories";
import { jsonResponse, problemResponse } from "@/test-utils";

import {
  AI_DEGRADED_STATUSES,
  describeAiAnalysis,
  describeScanOutcome,
  isActiveScan,
  repositoryScansKey,
  type ScanCountsOut,
  type ScanOut,
  scanKey,
  scanRefetchInterval,
  useCancelScan,
  useTriggerScan,
} from "./scans";

function sampleCounts(overrides: Partial<ScanCountsOut> = {}): ScanCountsOut {
  return {
    critical: 1,
    high: 2,
    medium: 0,
    low: 0,
    info: 0,
    findings: 3,
    new: 3,
    fixed: 0,
    reopened: 0,
    removed: 0,
    files_scanned: 10,
    files_skipped: 0,
    error_count: 0,
    ...overrides,
  };
}

function sampleScan(overrides: Partial<ScanOut> = {}): ScanOut {
  return {
    id: "01970000-0000-7000-8000-000000000201",
    organization_id: "01970000-0000-7000-8000-000000000001",
    repository_id: "01970000-0000-7000-8000-000000000101",
    repository_full_name: "acme/payments-api",
    requested_mode: "full",
    mode: "full",
    status: "completed",
    requested_before_sha: null,
    requested_after_sha: null,
    before_sha: null,
    commit_sha: "a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4e5f6a1b2",
    fallback_reason: null,
    failure_code: null,
    failure_reason: null,
    attempts: 1,
    max_attempts: 3,
    created_at: "2026-12-08T12:00:00Z",
    started_at: "2026-12-08T12:00:02Z",
    finished_at: "2026-12-08T12:00:08Z",
    requeued_at: null,
    cancel_requested_at: null,
    cancelled_by_email: null,
    duration_seconds: 6,
    scanner: "aiscp-pattern-rules",
    engine_version: "1.0.0",
    ruleset_hash: "h".repeat(64),
    counts: sampleCounts(),
    ...overrides,
  } as ScanOut;
}

function makeWrapper(client: QueryClient) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return createElement(QueryClientProvider, { client }, children);
  };
}

describe("scans helpers & hooks", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("computes scanRefetchInterval accurately for active, cancelling and terminal scans", () => {
    expect(scanRefetchInterval(undefined)).toBe(false);
    expect(scanRefetchInterval([])).toBe(false);
    expect(scanRefetchInterval([{ status: "completed" }, { status: "failed" }])).toBe(false);
    expect(scanRefetchInterval([{ status: "cancelled" }])).toBe(false);
    expect(scanRefetchInterval([{ status: "pending" }])).toBe(2000);
    expect(scanRefetchInterval([{ status: "completed" }, { status: "running" }])).toBe(2000);
    expect(
      isActiveScan("running") && scanRefetchInterval([{ status: "running" }]) === 2000,
    ).toBe(true);
  });

  it("describes AI analysis provenance honestly (quick task 261209-0o7)", () => {
    const ran = sampleScan({
      ai_analysis: {
        status: "ran",
        provider: "openai",
        model: "gpt-x",
        prompt_version: "2026-12-09.1",
        files_analyzed: 12,
        files_skipped: 0,
        files_failed: 0,
        findings_reported: 0,
        findings_rejected: 0,
        hints_confirmed: 0,
        hints_rejected: 0,
        hints_unanswered: 0,
        notices: [],
      },
    });
    expect(describeAiAnalysis(ran)).toBe("AI analysis: openai/gpt-x, 12 files");
    expect(describeScanOutcome(ran)).toEqual({ label: "Completed", tone: "ok" });

    const notice = "AI analysis did not run: no AI provider or API key is configured.";
    const notConfigured = sampleScan({
      ai_analysis: {
        status: "not_configured",
        provider: null,
        model: null,
        prompt_version: null,
        files_analyzed: 0,
        files_skipped: 0,
        files_failed: 0,
        findings_reported: 0,
        findings_rejected: 0,
        hints_confirmed: 0,
        hints_rejected: 0,
        hints_unanswered: 0,
        notices: [notice],
      },
    });
    expect(describeAiAnalysis(notConfigured)).toBe(notice);
    expect(describeScanOutcome(notConfigured)).toEqual({
      label: "Completed with errors",
      tone: "warning",
      detail: notice,
    });

    const partial = sampleScan({
      ai_analysis: {
        status: "partial",
        provider: "anthropic",
        model: "claude-x",
        prompt_version: "2026-12-09.1",
        files_analyzed: 2,
        files_skipped: 3,
        files_failed: 0,
        findings_reported: 1,
        findings_rejected: 1,
        hints_confirmed: 0,
        hints_rejected: 0,
        hints_unanswered: 0,
        notices: ["AI analysis skipped 3 files (per-scan limit 2)"],
      },
    });
    expect(describeAiAnalysis(partial)).toBe(
      "AI analysis: anthropic/claude-x, 2 files. AI analysis skipped 3 files (per-scan limit 2)",
    );
    expect(describeScanOutcome(partial).label).toBe("Completed");

    expect(describeAiAnalysis(sampleScan({ ai_analysis: null }))).toBeNull();
    expect(describeAiAnalysis(sampleScan({}))).toBeNull();
    expect(AI_DEGRADED_STATUSES.has("auth_failed")).toBe(true);
    expect(AI_DEGRADED_STATUSES.has("none_analyzed")).toBe(true);
    expect(AI_DEGRADED_STATUSES.has("config_invalid")).toBe(true);
    expect(AI_DEGRADED_STATUSES.has("ran")).toBe(false);
    expect(AI_DEGRADED_STATUSES.has("partial")).toBe(false);

    const noneAnalyzed = sampleScan({
      status: "completed",
      ai_analysis: {
        status: "none_analyzed",
        provider: "openai",
        model: "gpt-x",
        prompt_version: "p",
        files_analyzed: 0,
        files_skipped: 0,
        files_failed: 2,
        findings_reported: 0,
        findings_rejected: 0,
        hints_confirmed: 0,
        hints_rejected: 0,
        hints_unanswered: 0,
        notices: ["AI analysis did not analyze any file; regex rule results were kept."],
      },
    });
    expect(describeScanOutcome(noneAnalyzed).label).toBe("Completed with errors");
    expect(describeAiAnalysis(noneAnalyzed)).toBe(
      "AI analysis did not analyze any file; regex rule results were kept.",
    );
  });

  it("describes scan outcomes honestly across all states", () => {
    expect(describeScanOutcome(sampleScan({ status: "pending", counts: null }))).toEqual({
      label: "Pending",
      tone: "neutral",
    });

    expect(
      describeScanOutcome(sampleScan({ status: "running", counts: null, cancel_requested_at: null })),
    ).toEqual({
      label: "Running",
      tone: "warning",
    });

    expect(
      describeScanOutcome(
        sampleScan({ status: "running", counts: null, cancel_requested_at: "2026-12-08T12:00:04Z" }),
      ),
    ).toEqual({
      label: "Cancelling…",
      tone: "neutral",
    });

    expect(describeScanOutcome(sampleScan({ status: "completed", counts: sampleCounts() }))).toEqual({
      label: "Completed",
      tone: "ok",
    });

    expect(
      describeScanOutcome(
        sampleScan({ status: "completed", counts: sampleCounts({ error_count: 3 }) }),
      ),
    ).toEqual({
      label: "Completed with errors",
      tone: "warning",
      detail: "3 files had errors",
    });

    expect(
      describeScanOutcome(
        sampleScan({
          status: "failed",
          counts: null,
          failure_reason: "Repository clone timed out.",
        }),
      ),
    ).toEqual({
      label: "Failed",
      tone: "error",
      detail: "Repository clone timed out.",
    });

    const cancelledWithEmail = describeScanOutcome(
      sampleScan({
        status: "cancelled",
        counts: null,
        cancelled_by_email: "alice@example.com",
        finished_at: "2026-12-08T12:05:00Z",
      }),
    );
    expect(cancelledWithEmail.label).toBe("Cancelled");
    expect(cancelledWithEmail.tone).toBe("neutral");
    expect(cancelledWithEmail.detail).toContain("Cancelled by alice@example.com at ");

    const cancelledNoEmail = describeScanOutcome(
      sampleScan({
        status: "cancelled",
        counts: null,
        cancelled_by_email: null,
        finished_at: "2026-12-08T12:05:00Z",
      }),
    );
    expect(cancelledNoEmail.label).toBe("Cancelled");
    expect(cancelledNoEmail.detail?.startsWith("Cancelled at ")).toBe(true);
  });

  it("useTriggerScan posts mode and optional SHAs and invalidates related queries", async () => {
    const repoId = "01970000-0000-7000-8000-000000000101";
    const pendingScan = sampleScan({ status: "pending", counts: null });
    const bodies: unknown[] = [];
    const fetchMock = vi.fn(async (req: Request) => {
      bodies.push(JSON.parse(await req.text()));
      return jsonResponse({ scan: pendingScan, created: true }, 201);
    });
    vi.stubGlobal("fetch", fetchMock);

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invSpy = vi.spyOn(client, "invalidateQueries");

    const { result } = renderHook(() => useTriggerScan(repoId), { wrapper: makeWrapper(client) });

    let out: unknown;
    await act(async () => {
      out = await result.current.mutateAsync({ mode: "full" });
    });
    expect(out).toEqual({ scan: pendingScan, created: true });
    expect(bodies[0]).toEqual({ mode: "full" });

    await act(async () => {
      await result.current.mutateAsync({
        mode: "incremental",
        before_sha: "1".repeat(40),
        after_sha: "2".repeat(40),
      });
    });
    expect(bodies[1]).toEqual({
      mode: "incremental",
      before_sha: "1".repeat(40),
      after_sha: "2".repeat(40),
    });

    expect(invSpy).toHaveBeenCalledWith({ queryKey: ["repositories"] });
    expect(invSpy).toHaveBeenCalledWith({ queryKey: repositoryScansKey(repoId) });
    expect(invSpy).toHaveBeenCalledWith({ queryKey: ["findings"] });
  });

  it("useCancelScan handles 200 and 202, invalidates caches, and rejects 409 with problem detail", async () => {
    const repoId = "01970000-0000-7000-8000-000000000101";
    const scanId = "01970000-0000-7000-8000-000000000201";

    let nextResponse = () =>
      jsonResponse(sampleScan({ id: scanId, repository_id: repoId, status: "cancelled" }), 200);
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => nextResponse()),
    );

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invSpy = vi.spyOn(client, "invalidateQueries");
    const { result } = renderHook(() => useCancelScan(), { wrapper: makeWrapper(client) });

    let res200 = await result.current.mutateAsync({ scanId, repositoryId: repoId });
    expect(res200.status).toBe(200);
    expect(res200.scan.status).toBe("cancelled");
    expect(invSpy).toHaveBeenCalledWith({ queryKey: scanKey(scanId) });
    expect(invSpy).toHaveBeenCalledWith({ queryKey: repositoryScansKey(repoId) });
    expect(invSpy).toHaveBeenCalledWith({ queryKey: ["repositories", "detail", repoId] });

    nextResponse = () =>
      jsonResponse(
        sampleScan({
          id: scanId,
          repository_id: repoId,
          status: "running",
          cancel_requested_at: "2026-12-08T12:00:05Z",
        }),
        202,
      );
    res200 = await result.current.mutateAsync({ scanId, repositoryId: repoId });
    expect(res200.status).toBe(202);
    expect(res200.scan.cancel_requested_at).toBeTruthy();

    nextResponse = () => problemResponse(409, { detail: "Scan already completed." });
    await expect(result.current.mutateAsync({ scanId, repositoryId: repoId })).rejects.toThrow(
      ApiError,
    );
  });

  it("useRepositories and useRepository poll at 2000ms when active and stop when terminal", async () => {
    vi.useFakeTimers();
    try {
      const repoActive = sampleRepo({ last_scan_status: "running" });
      const repoDone = sampleRepo({ last_scan_status: "completed" });
      let active = true;
      const fetchMock = vi.fn(async (req: Request) => {
        const url = new URL(req.url);
        if (url.pathname === "/api/v1/repositories") {
          return jsonResponse({ items: [active ? repoActive : repoDone], total: 1 });
        }
        return jsonResponse(active ? repoActive : repoDone);
      });
      vi.stubGlobal("fetch", fetchMock);

      const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
      const { result: listHook } = renderHook(() => useRepositories(), {
        wrapper: makeWrapper(client),
      });
      const { result: detailHook } = renderHook(() => useRepository(repoActive.id), {
        wrapper: makeWrapper(client),
      });

      await act(async () => {
        await vi.advanceTimersByTimeAsync(50);
      });
      expect(listHook.current.data?.items[0]?.last_scan_status).toBe("running");
      expect(detailHook.current.data?.last_scan_status).toBe("running");
      const countAtFirstLoad = fetchMock.mock.calls.length;

      // Advance 2000ms while active -> triggers another poll cycle
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2050);
      });
      expect(fetchMock.mock.calls.length).toBeGreaterThan(countAtFirstLoad);

      // Flip backend state to completed and advance one more interval
      active = false;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2050);
      });
      expect(listHook.current.data?.items[0]?.last_scan_status).toBe("completed");
      expect(detailHook.current.data?.last_scan_status).toBe("completed");

      // Advance another 6000ms -> no further polls occur once terminal
      const countAfterTerminal = fetchMock.mock.calls.length;
      await act(async () => {
        await vi.advanceTimersByTimeAsync(6000);
      });
      expect(fetchMock.mock.calls.length).toBe(countAfterTerminal);
    } finally {
      vi.useRealTimers();
    }
  });
});
