"use client";

import { ArrowRight, ShieldAlert } from "lucide-react";
import Link from "next/link";

import { SeverityBadge } from "@/components/findings/severity";
import { QueryError } from "@/components/query-error";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useFindingsSummary } from "@/lib/api/findings";
import { SEVERITIES } from "@/lib/findings-filters";
import { cn } from "@/lib/utils";

const SEVERITY_BAR: Record<string, string> = {
  critical: "bg-severity-critical",
  high: "bg-severity-high",
  medium: "bg-severity-medium",
  low: "bg-severity-low",
  info: "bg-severity-info",
};

export function FindingsCard() {
  const query = useFindingsSummary();

  const totalOpen = SEVERITIES.reduce(
    (sum, sev) => sum + (query.data?.open_by_severity?.[sev] ?? 0),
    0,
  );
  const repoCount = query.data?.repositories_with_open ?? 0;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ShieldAlert aria-hidden="true" className="size-4 text-muted-foreground" />
          <h2 className="text-base leading-6 font-medium">Open findings</h2>
        </CardTitle>
        <CardDescription className="leading-5">
          Open and reopened findings across connected repositories.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {query.isPending ? (
          <div className="flex flex-col gap-2" data-testid="findings-card-skeleton">
            <Skeleton className="h-6 w-32" />
            <Skeleton className="h-24 w-full" />
          </div>
        ) : query.isError ? (
          <QueryError
            what="findings summary"
            error={query.error}
            onRetry={() => void query.refetch()}
          />
        ) : totalOpen === 0 ? (
          <div className="flex flex-col items-start gap-2 rounded-md border border-dashed p-4">
            <h3 className="text-base leading-6 font-medium">No open findings</h3>
            <p className="text-sm leading-5 text-muted-foreground">
              Run a scan from Repositories.
            </p>
            <Link
              href="/repositories"
              className={cn(buttonVariants({ variant: "link", size: "sm" }), "h-auto px-0")}
            >
              Go to Repositories
              <ArrowRight aria-hidden="true" className="size-3.5" />
            </Link>
          </div>
        ) : (
          <div className="flex flex-col gap-5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-4xl leading-10 font-medium tracking-[-0.02em] tabular-nums">
                {`${totalOpen} open`}
              </span>
              <span className="text-xs text-muted-foreground tabular-nums">
                {`${repoCount} ${repoCount === 1 ? "repository" : "repositories"} with open findings`}
              </span>
            </div>

            {/* Share of open findings by severity: one stacked bar, state colours only */}
            <div aria-hidden="true" className="flex h-2 w-full gap-0.5 overflow-hidden rounded-full">
              {SEVERITIES.map((sev) => {
                const count = query.data.open_by_severity[sev] ?? 0;
                if (count === 0) return null;
                return (
                  <span
                    key={sev}
                    className={cn("h-full first:rounded-l-full last:rounded-r-full", SEVERITY_BAR[sev])}
                    style={{ flexGrow: count }}
                  />
                );
              })}
            </div>

            <ul className="flex flex-col divide-y border-y">
              {SEVERITIES.map((sev) => {
                const count = query.data.open_by_severity[sev] ?? 0;
                return (
                  <li key={sev}>
                    <Link
                      href={`/findings?severity=${sev}&status=open&status=reopened`}
                      className={cn(
                        "flex h-9 items-center justify-between px-1 text-sm transition-colors hover:bg-muted/60",
                        count === 0 && "opacity-60",
                      )}
                    >
                      <SeverityBadge severity={sev} />
                      <span className="font-mono text-xs tabular-nums text-foreground">{count}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>

            <Link
              href="/findings"
              className={cn(buttonVariants({ variant: "outline", size: "sm" }), "w-fit")}
            >
              View findings
              <ArrowRight aria-hidden="true" className="size-3.5" />
            </Link>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
