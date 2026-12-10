"use client";

import { ChevronDown, ChevronRight, Download, FileWarning, History } from "lucide-react";
import Link from "next/link";
import { Fragment, useState } from "react";

import { QueryError } from "@/components/query-error";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api, unwrap } from "@/lib/api/client";
import { repositoryErrorMessage } from "@/lib/api/repositories";
import {
  describeAiAnalysis,
  describeScanOutcome,
  isAiDegraded,
  isActiveScan,
  type ScanOut,
  scanReportUrl,
  useRepositoryScans,
  useScan,
} from "@/lib/api/scans";
import { formatRelative, formatTimestamp, useNow } from "@/lib/relative-time";
import { cn } from "@/lib/utils";

import { CancelScanButton } from "./cancel-scan-button";
import { ScanStatusBadge } from "./status-badges";

function formatModeLabel(scan: Pick<ScanOut, "requested_mode" | "mode">): string {
  const effective = scan.mode ?? scan.requested_mode;
  if (scan.requested_mode === "incremental" && effective === "full" && scan.mode === "full") {
    return "Incremental → Full";
  }
  return effective === "incremental" ? "Incremental" : "Full";
}

function ScanFileErrorsPanel({ scanId }: { scanId: string }) {
  const detail = useScan(scanId);

  if (detail.isPending) {
    return <Skeleton className="h-16 w-full" />;
  }
  if (detail.isError) {
    return (
      <QueryError what="file errors" error={detail.error} onRetry={() => void detail.refetch()} />
    );
  }
  const errors = detail.data.file_errors.slice(0, 50);
  if (errors.length === 0) {
    return <p className="text-xs text-muted-foreground">No per-file errors recorded.</p>;
  }
  return (
    <div className="flex flex-col gap-1.5 rounded-md border bg-muted/30 p-3">
      <p className="text-xs font-medium text-foreground">
        File errors (showing up to {errors.length})
      </p>
      <ul className="flex flex-col gap-1 text-xs">
        {errors.map((err, idx) => (
          <li key={`${err.file_path}-${idx}`} className="flex flex-wrap items-baseline gap-2">
            <span className="font-mono text-foreground">{err.file_path}</span>
            <span className="text-muted-foreground">{err.message}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function ScanHistoryCard({ repositoryId }: { repositoryId: string }) {
  const now = useNow();
  const scansQuery = useRepositoryScans(repositoryId);
  const [extraPages, setExtraPages] = useState<{
    forRepoId: string;
    items: ScanOut[];
    nextBefore: string | null;
  }>({ forRepoId: repositoryId, items: [], nextBefore: null });
  const [loadingMore, setLoadingMore] = useState(false);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  const [expandedScanId, setExpandedScanId] = useState<string | null>(null);

  const firstItems = scansQuery.data?.items ?? [];
  const hasLoadedExtra = extraPages.forRepoId === repositoryId && extraPages.items.length > 0;
  const seen = new Set(firstItems.map((item) => item.id));
  const combinedItems = hasLoadedExtra
    ? [...firstItems, ...extraPages.items.filter((item) => !seen.has(item.id))]
    : firstItems;

  const nextBefore =
    extraPages.forRepoId === repositoryId && extraPages.items.length > 0
      ? extraPages.nextBefore
      : (scansQuery.data?.next_before ?? null);

  const engineVersion = combinedItems[0]?.engine_version ?? "1.0.0";

  const handleLoadMore = async () => {
    if (!nextBefore || loadingMore) return;
    setLoadingMore(true);
    setLoadMoreError(null);
    try {
      const page = await unwrap(
        api.GET("/api/v1/repositories/{repository_id}/scans", {
          params: {
            path: { repository_id: repositoryId },
            query: { before: nextBefore, limit: 20 },
          },
        }),
      );
      setExtraPages((prev) => ({
        forRepoId: repositoryId,
        items:
          prev.forRepoId === repositoryId ? [...prev.items, ...page.items] : [...page.items],
        nextBefore: page.next_before ?? null,
      }));
    } catch (err) {
      setLoadMoreError(repositoryErrorMessage(err, "Couldn't load older scans."));
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <History aria-hidden="true" className="size-4 text-muted-foreground" />
          <h2 className="text-base leading-6 font-medium">Scan history</h2>
        </CardTitle>
        <CardDescription className="leading-5">
          Hybrid scanner: AI analysis (aiscp-llm) + pattern rules (aiscp-pattern-rules{" "}
          {engineVersion})
        </CardDescription>
      </CardHeader>
      <CardContent>
        {scansQuery.isPending ? (
          <div className="flex flex-col gap-2" data-testid="scan-history-skeleton">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : scansQuery.isError ? (
          <QueryError
            what="scan history"
            error={scansQuery.error}
            onRetry={() => void scansQuery.refetch()}
          />
        ) : combinedItems.length === 0 ? (
          <div className="flex flex-col items-center gap-2 rounded-md border border-dashed py-10 text-center">
            <h3 className="text-base leading-6 font-medium">No scans yet</h3>
            <p className="max-w-md text-sm leading-5 text-muted-foreground">
              Run a full scan to establish a baseline.
            </p>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>When</TableHead>
                  <TableHead>Mode</TableHead>
                  <TableHead>Commit</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Duration</TableHead>
                  <TableHead>Findings</TableHead>
                  <TableHead>Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {combinedItems.map((scan) => {
                  const outcome = describeScanOutcome(scan);
                  const aiDegraded = isAiDegraded(scan.ai_analysis?.status);
                  const aiLine = describeAiAnalysis(scan);
                  const ts = scan.started_at ?? scan.created_at;
                  const errorCount = scan.counts?.error_count ?? 0;
                  const isExpanded = expandedScanId === scan.id;
                  const hasCompletedCounts =
                    scan.status === "completed" && scan.counts !== null;

                  return (
                    <Fragment key={scan.id}>
                      <TableRow data-testid={`scan-row-${scan.id}`}>
                        <TableCell>
                          <span
                            className="tabular-nums text-sm"
                            title={formatTimestamp(ts)}
                          >
                            {formatRelative(Date.parse(ts), now)}
                          </span>
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-0.5">
                            <span title={scan.fallback_reason ?? undefined}>
                              {formatModeLabel(scan)}
                            </span>
                            {scan.fallback_reason ? (
                              <span className="text-xs text-muted-foreground">
                                {scan.fallback_reason}
                              </span>
                            ) : null}
                          </div>
                        </TableCell>
                        <TableCell>
                          {scan.commit_sha ? (
                            <div className="flex max-w-56 flex-col gap-0.5">
                              <span className="font-mono text-xs" title={scan.commit_sha}>
                                {scan.commit_sha.slice(0, 7)}
                              </span>
                              {scan.commit_subject ? (
                                <span
                                  className="truncate text-xs text-muted-foreground"
                                  title={scan.commit_subject}
                                >
                                  {scan.commit_subject}
                                </span>
                              ) : null}
                            </div>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-col gap-1">
                            <div className="w-fit">
                              <ScanStatusBadge
                                status={scan.status}
                                cancelRequestedAt={scan.cancel_requested_at}
                                errorCount={errorCount}
                                aiDegraded={aiDegraded}
                              />
                            </div>
                            {outcome.detail ? (
                              <p className="max-w-xs text-xs whitespace-normal text-muted-foreground">
                                {outcome.detail}
                              </p>
                            ) : null}
                            {aiLine && aiLine !== outcome.detail ? (
                              <p
                                data-testid={`scan-ai-${scan.id}`}
                                className={cn(
                                  "max-w-xs text-xs whitespace-normal",
                                  aiDegraded ? "text-status-warning" : "text-muted-foreground",
                                )}
                              >
                                {aiLine}
                              </p>
                            ) : null}
                          </div>
                        </TableCell>
                        <TableCell>
                          <span className="tabular-nums text-sm">
                            {scan.duration_seconds !== null ? `${scan.duration_seconds}s` : "—"}
                          </span>
                        </TableCell>
                        <TableCell>
                          {hasCompletedCounts && scan.counts ? (
                            <div className="flex flex-col gap-0.5">
                              <div className="flex flex-wrap items-center gap-2 text-xs tabular-nums">
                                <span className="text-severity-critical">
                                  Critical {scan.counts.critical}
                                </span>
                                <span className="text-severity-high">
                                  High {scan.counts.high}
                                </span>
                                <span className="text-severity-medium">
                                  Medium {scan.counts.medium}
                                </span>
                                <span className="text-severity-low">
                                  Low {scan.counts.low}
                                </span>
                                <span className="text-severity-info">
                                  Info {scan.counts.info}
                                </span>
                              </div>
                              <span className="text-xs tabular-nums text-muted-foreground">
                                +{scan.counts.new} new / {scan.counts.fixed} fixed
                              </span>
                            </div>
                          ) : (
                            <span className="text-muted-foreground">—</span>
                          )}
                        </TableCell>
                        <TableCell>
                          <div className="flex flex-wrap items-center gap-2">
                            {isActiveScan(scan.status) ? <CancelScanButton scan={scan} /> : null}
                            {scan.status === "completed" ? (
                              <Link
                                href={`/findings?repository_id=${encodeURIComponent(scan.repository_id)}&new_in_scan=${encodeURIComponent(scan.id)}`}
                                className={cn(
                                  buttonVariants({ variant: "link", size: "sm" }),
                                  "h-7 px-0 text-xs",
                                )}
                              >
                                View new findings
                              </Link>
                            ) : null}
                            {scan.status === "completed" ||
                            scan.status === "failed" ||
                            scan.status === "cancelled" ? (
                              <>
                                <a
                                  href={scanReportUrl(scan.id, "json")}
                                  download={`aiscp-scan-${scan.id}.json`}
                                  className={cn(
                                    buttonVariants({ variant: "outline", size: "sm" }),
                                    "h-7 text-xs",
                                  )}
                                >
                                  <Download aria-hidden="true" className="size-3" />
                                  Report (JSON)
                                </a>
                                <a
                                  href={scanReportUrl(scan.id, "markdown")}
                                  download={`aiscp-scan-${scan.id}.md`}
                                  className={cn(
                                    buttonVariants({ variant: "outline", size: "sm" }),
                                    "h-7 text-xs",
                                  )}
                                >
                                  <Download aria-hidden="true" className="size-3" />
                                  Report (Markdown)
                                </a>
                              </>
                            ) : null}
                            {errorCount > 0 ? (
                              <Button
                                type="button"
                                variant="outline"
                                size="sm"
                                className="h-7 text-xs"
                                onClick={() =>
                                  setExpandedScanId((curr) => (curr === scan.id ? null : scan.id))
                                }
                              >
                                <FileWarning aria-hidden="true" className="size-3" />
                                {isExpanded ? (
                                  <>
                                    <ChevronDown aria-hidden="true" className="size-3" />
                                    Hide errors
                                  </>
                                ) : (
                                  <>
                                    <ChevronRight aria-hidden="true" className="size-3" />
                                    {`File errors (${errorCount})`}
                                  </>
                                )}
                              </Button>
                            ) : null}
                          </div>
                        </TableCell>
                      </TableRow>
                      {isExpanded ? (
                        <TableRow data-testid={`scan-errors-row-${scan.id}`}>
                          <TableCell colSpan={7}>
                            <ScanFileErrorsPanel scanId={scan.id} />
                          </TableCell>
                        </TableRow>
                      ) : null}
                    </Fragment>
                  );
                })}
              </TableBody>
            </Table>

            {loadMoreError ? (
              <Alert variant="destructive">
                <AlertDescription>{loadMoreError}</AlertDescription>
              </Alert>
            ) : null}

            {nextBefore ? (
              <div className="flex justify-center">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={loadingMore}
                  onClick={() => void handleLoadMore()}
                >
                  {loadingMore ? "Loading…" : "Load more"}
                </Button>
              </div>
            ) : null}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
