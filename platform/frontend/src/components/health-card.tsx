"use client";

import { useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import type { ReactNode } from "react";

import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api, unwrap } from "@/lib/api/client";
import { ApiError, problemFrom } from "@/lib/api/problem";
import { formatRelative, useNow } from "@/lib/relative-time";

const REFETCH_MS = 30_000;

async function fetchLive() {
  return unwrap(api.GET("/api/v1/health/live"));
}

/** A 503 from /ready is data ("Not ready"), not a fetch failure. */
async function fetchReady() {
  const { data, error, response } = await api.GET("/api/v1/health/ready");
  if (response.status === 200 && data) return { ready: true as const };
  if (response.status === 503) return { ready: false as const };
  throw problemFrom(response, error);
}

function Row({
  label,
  checkedAt,
  now,
  children,
}: {
  label: string;
  checkedAt: number;
  now: number;
  children: ReactNode;
}) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className="text-sm leading-5">{label}</span>
      <span className="flex items-center gap-2">
        {checkedAt > 0 ? (
          <span className="text-xs leading-4 text-muted-foreground tabular-nums">
            Checked {formatRelative(checkedAt, now)}
          </span>
        ) : null}
        {children}
      </span>
    </div>
  );
}

function RowSkeleton() {
  return (
    <div className="flex items-center justify-between gap-4">
      <Skeleton className="h-5 w-32" />
      <Skeleton className="h-5 w-20" />
    </div>
  );
}

export function HealthCard() {
  const now = useNow();
  const live = useQuery({ queryKey: ["health", "live"], queryFn: fetchLive, refetchInterval: REFETCH_MS });
  const ready = useQuery({ queryKey: ["health", "ready"], queryFn: fetchReady, refetchInterval: REFETCH_MS });

  const refresh = () => {
    void live.refetch();
    void ready.refetch();
  };

  const apiDown = live.isError;
  const notReady = ready.data?.ready === false;
  const requestId = [live.error, ready.error].find((e): e is ApiError => e instanceof ApiError)?.requestId;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle>
          <h2 className="text-base leading-6 font-semibold">System health</h2>
        </CardTitle>
        <Tooltip>
          <TooltipTrigger
            render={
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="size-8"
                aria-label="Refresh health"
                onClick={refresh}
              />
            }
          >
            <RefreshCw aria-hidden="true" className="size-4" />
          </TooltipTrigger>
          <TooltipContent>Refresh health</TooltipContent>
        </Tooltip>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {live.isPending ? (
          <RowSkeleton />
        ) : (
          <Row label="API" checkedAt={live.dataUpdatedAt || live.errorUpdatedAt} now={now}>
            {apiDown ? (
              <StatusBadge tone="error">Unreachable</StatusBadge>
            ) : (
              <StatusBadge tone="ok">Live</StatusBadge>
            )}
          </Row>
        )}
        {ready.isPending ? (
          <RowSkeleton />
        ) : (
          <Row label="Database & migrations" checkedAt={ready.dataUpdatedAt || ready.errorUpdatedAt} now={now}>
            {ready.isError ? (
              <StatusBadge tone="neutral">Unknown</StatusBadge>
            ) : notReady ? (
              <StatusBadge tone="warning">Not ready</StatusBadge>
            ) : (
              <StatusBadge tone="ok">Ready</StatusBadge>
            )}
          </Row>
        )}
        {apiDown ? (
          <Alert variant="destructive">
            <AlertDescription>
              The API isn&apos;t responding. Start the backend (<code className="font-mono">127.0.0.1:8000</code>)
              and select Refresh health.
              {requestId ? <span className="block font-mono text-xs leading-4">Request {requestId}</span> : null}
            </AlertDescription>
          </Alert>
        ) : null}
        {notReady ? (
          <Alert variant="warning">
            <AlertDescription>
              The database is unreachable or migrations are pending. Run{" "}
              <code className="font-mono">alembic upgrade head</code> and select Refresh health.
            </AlertDescription>
          </Alert>
        ) : null}
      </CardContent>
    </Card>
  );
}
