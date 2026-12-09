"use client";

import { ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";

import { PageHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { ScanOriginLabel } from "@/components/scan-origin-label";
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
import { useFindings } from "@/lib/api/findings";
import { useRepositories } from "@/lib/api/repositories";
import {
  DEFAULT_ACTIVE_STATUSES,
  type FindingFilters,
  parseFindingFilters,
  serializeFindingFilters,
} from "@/lib/findings-filters";
import { formatRelative, useNow } from "@/lib/relative-time";
import { cn } from "@/lib/utils";

import { FindingsFiltersBar } from "./findings-filters-bar";
import { FindingStatusBadge, SeverityBadge } from "./severity";

export function FindingsView() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const now = useNow();

  const hasStatusKey = searchParams.has("status");
  const urlFilters = parseFindingFilters(searchParams);
  const activeFilters: FindingFilters = hasStatusKey
    ? urlFilters
    : { ...urlFilters, statuses: [...DEFAULT_ACTIVE_STATUSES] };

  const hasCustomFilter = Boolean(
    urlFilters.repositoryId ||
      urlFilters.severities.length > 0 ||
      urlFilters.ruleId ||
      urlFilters.scanner ||
      urlFilters.newInScan ||
      hasStatusKey,
  );

  const reposQuery = useRepositories();
  const findingsQuery = useFindings(activeFilters);

  const updateFilters = (next: FindingFilters) => {
    const serialized = serializeFindingFilters(next).toString();
    router.replace(serialized ? `/findings?${serialized}` : "/findings");
  };

  const clearFilters = () => {
    router.replace("/findings");
  };

  const items = findingsQuery.data?.items ?? [];
  const total = findingsQuery.data?.total ?? 0;
  const pageSize = findingsQuery.data?.page_size ?? 25;
  const page = findingsQuery.data?.page ?? activeFilters.page;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6">
      <PageHeader
        title="Findings"
        description="Security findings detected by code pattern and secret rules across connected repositories."
      />

      <FindingsFiltersBar
        key={activeFilters.ruleId ?? ""}
        filters={activeFilters}
        repositories={reposQuery.data?.items ?? []}
        onChange={updateFilters}
        onClear={clearFilters}
      />

      {!hasStatusKey ? (
        <p className="text-xs text-muted-foreground">
          Showing Open and Reopened findings by default. Select Fixed, Removed or Ignored above to
          view historical findings.
        </p>
      ) : null}

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-4">
          <div className="flex flex-col gap-1">
            <CardTitle>
              <h2 className="text-base leading-6 font-semibold">Findings list</h2>
            </CardTitle>
            <CardDescription className="leading-5 tabular-nums">
              {findingsQuery.data
                ? `${total} ${total === 1 ? "finding" : "findings"} matching current filters`
                : "Loading findings…"}
            </CardDescription>
          </div>
        </CardHeader>
        <CardContent>
          {findingsQuery.isPending ? (
            <div className="flex flex-col gap-2" data-testid="findings-skeleton">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : findingsQuery.isError ? (
            <QueryError
              what="findings"
              error={findingsQuery.error}
              onRetry={() => void findingsQuery.refetch()}
            />
          ) : items.length === 0 ? (
            hasCustomFilter ? (
              <div className="flex flex-col items-center gap-3 rounded-md border border-dashed py-12 text-center">
                <ShieldAlert aria-hidden="true" className="size-6 text-muted-foreground" />
                <h3 className="text-base leading-6 font-semibold">
                  No findings match these filters
                </h3>
                <p className="max-w-md text-sm leading-5 text-muted-foreground">
                  Adjust or clear active filters to inspect other findings.
                </p>
                <Button type="button" variant="outline" size="sm" onClick={clearFilters}>
                  Clear filters
                </Button>
              </div>
            ) : (
              <div className="flex flex-col items-center gap-3 rounded-md border border-dashed py-12 text-center">
                <ShieldAlert aria-hidden="true" className="size-6 text-muted-foreground" />
                <h3 className="text-base leading-6 font-semibold">No findings yet</h3>
                <p className="max-w-md text-sm leading-5 text-muted-foreground">
                  Run a scan from Repositories to see results.
                </p>
                <Link
                  href="/repositories"
                  className={cn(buttonVariants({ variant: "outline", size: "sm" }))}
                >
                  Go to Repositories
                </Link>
              </div>
            )
          ) : (
            <div className="flex flex-col gap-4">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Severity</TableHead>
                    <TableHead>Rule</TableHead>
                    <TableHead>Repository</TableHead>
                    <TableHead>Location</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Last seen</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {items.map((f) => {
                    const location = `${f.file_path}:${f.line}`;
                    return (
                      <TableRow key={f.id} data-testid={`finding-row-${f.id}`}>
                        <TableCell>
                          <SeverityBadge severity={f.severity} />
                        </TableCell>
                        <TableCell>
                          <Link
                            href={`/findings/${f.id}`}
                            className="flex flex-col gap-0.5 hover:underline"
                          >
                            <span className="text-sm font-semibold text-foreground">
                              {f.rule_name}
                            </span>
                            <span className="font-mono text-xs text-muted-foreground">
                              {f.rule_id}
                            </span>
                          </Link>
                          <ScanOriginLabel
                            className="mt-1"
                            mode={f.origin?.scan_mode}
                            commitSha={f.origin?.commit_sha}
                            commitSubject={f.origin?.commit_subject}
                          />
                        </TableCell>
                        <TableCell>
                          <span className="text-sm text-foreground">{f.repository_full_name}</span>
                        </TableCell>
                        <TableCell>
                          <span
                            className="block max-w-xs truncate font-mono text-xs text-foreground"
                            title={location}
                          >
                            {location}
                          </span>
                        </TableCell>
                        <TableCell>
                          <FindingStatusBadge status={f.status} />
                        </TableCell>
                        <TableCell>
                          <span
                            className="tabular-nums text-sm text-muted-foreground"
                            title={new Date(f.last_seen_at).toLocaleString()}
                          >
                            {formatRelative(Date.parse(f.last_seen_at), now)}
                          </span>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground tabular-nums">
                <span>{`Page ${page} of ${totalPages} (${total} total)`}</span>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-8"
                    disabled={page <= 1}
                    onClick={() => updateFilters({ ...activeFilters, page: page - 1 })}
                  >
                    Previous
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-8"
                    disabled={page >= totalPages}
                    onClick={() => updateFilters({ ...activeFilters, page: page + 1 })}
                  >
                    Next
                  </Button>
                </div>
              </div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
