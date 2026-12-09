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
          <h2 className="text-base leading-6 font-semibold">Open findings</h2>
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
            <h3 className="text-base leading-6 font-semibold">No open findings</h3>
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
          <div className="flex flex-col gap-4">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="text-2xl leading-8 font-semibold tabular-nums">
                {`${totalOpen} open`}
              </span>
              <span className="text-xs text-muted-foreground tabular-nums">
                {`${repoCount} ${repoCount === 1 ? "repository" : "repositories"} with open findings`}
              </span>
            </div>

            <ul className="flex flex-col gap-2">
              {SEVERITIES.map((sev) => {
                const count = query.data.open_by_severity[sev] ?? 0;
                return (
                  <li key={sev}>
                    <Link
                      href={`/findings?severity=${sev}&status=open&status=reopened`}
                      className="flex items-center justify-between rounded-md border px-3 py-1.5 text-sm hover:bg-muted/50"
                    >
                      <SeverityBadge severity={sev} />
                      <span className="font-mono text-xs font-semibold tabular-nums text-foreground">
                        {count}
                      </span>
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
