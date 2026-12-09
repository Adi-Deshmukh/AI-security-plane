"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { StatusTone } from "@/components/status-badge";

import { api, unwrap } from "./client";
import { problemFrom } from "./problem";
import { REPOSITORIES_KEY, repositoryDetailKey } from "./repositories";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type ScanOut = Schemas["ScanOut"];
export type ScanDetailOut = Schemas["ScanDetailOut"];
export type ScanListOut = Schemas["ScanListOut"];
export type ScanTriggerIn = Schemas["ScanTriggerIn"];
export type ScanTriggerOut = Schemas["ScanTriggerOut"];
export type ScanCountsOut = Schemas["ScanCountsOut"];
export type ScanFileErrorOut = Schemas["ScanFileErrorOut"];
export type ScanMode = Schemas["ScanMode"];
export type ScanAiAnalysisOut = Schemas["ScanAiAnalysisOut"];

/**
 * AI statuses where AI analysis did not run, or analyzed no file, for the scan (quick task
 * 261209-0o7, review WR-03). A completed scan with one of these must never look like a clean scan.
 */
export const AI_DEGRADED_STATUSES: ReadonlySet<string> = new Set([
  "not_configured",
  "key_undecryptable",
  "auth_failed",
  "none_analyzed",
  "config_invalid",
]);

export function isAiDegraded(status: string | null | undefined): boolean {
  return status != null && AI_DEGRADED_STATUSES.has(status);
}

/** One-line AI provenance for a scan, using the backend notices verbatim; null when absent. */
export function describeAiAnalysis(scan: Pick<ScanOut, "ai_analysis">): string | null {
  const ai = scan.ai_analysis;
  if (!ai) return null;
  const notices = ai.notices ?? [];
  const analyzedSome = (ai.files_analyzed ?? 0) > 0;
  if ((ai.status === "ran" || ai.status === "partial" || analyzedSome) && ai.provider && ai.model) {
    const files = ai.files_analyzed ?? 0;
    const base = `AI analysis: ${ai.provider}/${ai.model}, ${files} ${files === 1 ? "file" : "files"}`;
    return notices.length > 0 ? `${base}. ${notices.join(" ")}` : base;
  }
  if (notices.length > 0) return notices.join(" ");
  return `AI analysis status: ${ai.status}`;
}

export interface ScanOutcomeDescription {
  label: string;
  tone: StatusTone;
  detail?: string;
}

export interface CancelScanResult {
  scan: ScanOut;
  status: number;
}

export type CancelScanInput = string | { scanId: string; repositoryId?: string };

export function repositoryScansKey(repositoryId: string) {
  return ["scans", "repository", repositoryId] as const;
}

export function scanKey(id: string) {
  return ["scans", "detail", id] as const;
}

export function isActiveScan(status: string | null | undefined): boolean {
  return status === "pending" || status === "running";
}

export function scanRefetchInterval(
  scans: readonly { status: string }[] | undefined,
): number | false {
  if (!scans || scans.length === 0) return false;
  return scans.some((scan) => isActiveScan(scan.status)) ? 2000 : false;
}

export function scanReportUrl(scanId: string, format: "json" | "markdown"): string {
  return `/api/v1/scans/${encodeURIComponent(scanId)}/report?format=${format}`;
}

export function describeScanOutcome(
  scan: Pick<
    ScanOut,
    | "status"
    | "counts"
    | "failure_reason"
    | "cancel_requested_at"
    | "cancelled_by_email"
    | "finished_at"
    | "created_at"
  > &
    Partial<Pick<ScanOut, "ai_analysis">>,
): ScanOutcomeDescription {
  switch (scan.status) {
    case "not_scanned":
      return { label: "Not scanned", tone: "neutral" };
    case "pending":
      return { label: "Pending", tone: "neutral" };
    case "running":
      if (scan.cancel_requested_at) {
        return { label: "Cancelling…", tone: "neutral" };
      }
      return { label: "Running", tone: "warning" };
    case "completed": {
      if (scan.ai_analysis && isAiDegraded(scan.ai_analysis.status)) {
        return {
          label: "Completed with errors",
          tone: "warning",
          detail: describeAiAnalysis(scan) ?? undefined,
        };
      }
      const errorCount = scan.counts?.error_count ?? 0;
      if (errorCount > 0) {
        const noun = errorCount === 1 ? "file" : "files";
        return {
          label: "Completed with errors",
          tone: "warning",
          detail: `${errorCount} ${noun} had errors`,
        };
      }
      return { label: "Completed", tone: "ok" };
    }
    case "failed":
      return {
        label: "Failed",
        tone: "error",
        detail: scan.failure_reason ?? undefined,
      };
    case "cancelled": {
      const ts = scan.finished_at ?? scan.created_at;
      const formattedTime = new Date(ts).toLocaleString();
      const detail = scan.cancelled_by_email
        ? `Cancelled by ${scan.cancelled_by_email} at ${formattedTime}`
        : `Cancelled at ${formattedTime}`;
      return {
        label: "Cancelled",
        tone: "neutral",
        detail,
      };
    }
    default:
      return { label: scan.status, tone: "neutral" };
  }
}

export function useRepositoryScans(repositoryId: string, before?: string | null, limit = 20) {
  return useQuery({
    queryKey: [...repositoryScansKey(repositoryId), before ?? null, limit],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/repositories/{repository_id}/scans", {
          params: {
            path: { repository_id: repositoryId },
            query: {
              ...(before ? { before } : {}),
              limit,
            },
          },
        }),
      ),
    enabled: Boolean(repositoryId),
    refetchInterval: (query) => (before ? false : scanRefetchInterval(query.state.data?.items)),
    refetchIntervalInBackground: false,
  });
}

export function useScan(scanId: string) {
  return useQuery({
    queryKey: scanKey(scanId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/scans/{scan_id}", {
          params: { path: { scan_id: scanId } },
        }),
      ),
    enabled: Boolean(scanId),
    refetchInterval: (query) => {
      const scan = query.state.data;
      return scan && isActiveScan(scan.status) ? 2000 : false;
    },
    refetchIntervalInBackground: false,
  });
}

export function useTriggerScan(repositoryId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: (input: ScanTriggerIn) => {
      const body: ScanTriggerIn = {
        mode: input.mode,
        ...(input.before_sha ? { before_sha: input.before_sha } : {}),
        ...(input.after_sha ? { after_sha: input.after_sha } : {}),
      };
      return unwrap(
        api.POST("/api/v1/repositories/{repository_id}/scans", {
          params: { path: { repository_id: repositoryId } },
          body,
        }),
      );
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
      void queryClient.invalidateQueries({ queryKey: repositoryScansKey(repositoryId) });
      void queryClient.invalidateQueries({ queryKey: ["findings"] });
    },
  });
}

export function useCancelScan() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: 0,
    mutationFn: async (input: CancelScanInput): Promise<CancelScanResult> => {
      const scanId = typeof input === "string" ? input : input.scanId;
      const { data, error, response } = await api.POST("/api/v1/scans/{scan_id}/cancel", {
        params: { path: { scan_id: scanId } },
      });
      if (!response.ok) throw problemFrom(response, error);
      return { scan: data as ScanOut, status: response.status };
    },
    onSettled: (result, _err, input) => {
      const scanId = typeof input === "string" ? input : input.scanId;
      const repoId =
        (typeof input === "object" ? input.repositoryId : undefined) ??
        result?.scan.repository_id;
      void queryClient.invalidateQueries({ queryKey: scanKey(scanId) });
      if (repoId) {
        void queryClient.invalidateQueries({ queryKey: repositoryScansKey(repoId) });
        void queryClient.invalidateQueries({ queryKey: repositoryDetailKey(repoId) });
      }
      void queryClient.invalidateQueries({ queryKey: REPOSITORIES_KEY });
    },
  });
}
