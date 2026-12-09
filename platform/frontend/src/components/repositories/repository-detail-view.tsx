"use client";

import { ArrowLeft, ExternalLink, GitBranch, GitCommitHorizontal, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { toast } from "sonner";

import { QueryError } from "@/components/query-error";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  repositoryErrorMessage,
  syncOutcome,
  useRepository,
  useSyncRepository,
} from "@/lib/api/repositories";
import { isActiveScan, isAiDegraded, useRepositoryScans } from "@/lib/api/scans";
import { formatRelative, useNow } from "@/lib/relative-time";
import { cn } from "@/lib/utils";

import { CancelScanButton } from "./cancel-scan-button";
import { CiInstallButton } from "./ci-install-button";
import { RemoveRepositoryDialog } from "./repositories-view";
import { RunScanButton } from "./run-scan-button";
import { ScanHistoryCard } from "./scan-history-card";
import {
  CiStatusBadge,
  ConnectionStatusBadge,
  PermissionBadges,
  ScanStatusBadge,
  VisibilityBadge,
} from "./status-badges";

function MetadataField({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 border-b pb-3 last:border-b-0 last:pb-0">
      <dt className="text-xs leading-4 text-muted-foreground">{label}</dt>
      <dd className="text-sm leading-5 text-foreground">{children}</dd>
    </div>
  );
}

export function RepositoryDetailView({ repositoryId }: { repositoryId: string }) {
  const router = useRouter();
  const now = useNow();
  const query = useRepository(repositoryId);
  const scansQuery = useRepositoryScans(repositoryId);
  const sync = useSyncRepository();

  if (query.isPending) {
    return (
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-6" data-testid="repo-detail-skeleton">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-48 w-full" />
        <Skeleton className="h-36 w-full" />
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-4">
        <Link href="/repositories" className={cn(buttonVariants({ variant: "link", size: "sm" }), "w-fit px-0")}>
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back to repositories
        </Link>
        <QueryError what="repository details" error={query.error} onRetry={() => void query.refetch()} />
      </div>
    );
  }

  const repo = query.data;
  const scans = scansQuery.data?.items ?? [];
  const activeScan = scans.find((s) => isActiveScan(s.status));
  const latestScan = scans[0];

  const handleSync = () => {
    sync.mutate(repo.id, {
      onSuccess: (updated) => {
        const outcome = syncOutcome(updated);
        if (outcome.ok) toast.success(outcome.message);
        else toast.error(outcome.message);
      },
      onError: (err) => toast.error(repositoryErrorMessage(err, "Couldn't sync repository.")),
    });
  };

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-6">
      <div className="flex flex-col gap-3">
        <Link href="/repositories" className={cn(buttonVariants({ variant: "link", size: "sm" }), "w-fit px-0")}>
          <ArrowLeft aria-hidden="true" className="size-4" />
          Back to repositories
        </Link>

        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-start">
          <div className="flex flex-col gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl leading-8 font-semibold">{repo.full_name}</h1>
              <VisibilityBadge isPrivate={repo.is_private} />
              <Badge variant="outline" className="font-normal">
                GitHub
              </Badge>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <ConnectionStatusBadge status={repo.connection_status} />
              <ScanStatusBadge
                status={repo.last_scan_status}
                cancelRequestedAt={latestScan?.cancel_requested_at}
                errorCount={latestScan?.counts?.error_count}
                aiDegraded={isAiDegraded(
                  latestScan?.ai_analysis?.status ?? repo.last_scan_ai_status,
                )}
              />
              <PermissionBadges canRead={repo.can_read} canWrite={repo.can_write} />
              <CiStatusBadge status={repo.ci_status} />
            </div>
            {repo.ci_status === "failed" ? (
              <p className="text-sm text-muted-foreground">
                Push scan setup failed
                {repo.ci_error ? (
                  <>
                    {" "}
                    (<span className="font-mono text-xs">{repo.ci_error}</span>)
                  </>
                ) : null}
                . Check that the GitHub token has the repo and workflow scopes, then retry.
              </p>
            ) : null}
            {repo.can_write === null ? (
              <p className="text-sm text-muted-foreground">
                Write access: unknown. GitHub does not report a fine-grained token&apos;s repository
                permissions; it is verified when a PR is opened (Phase 5).
              </p>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <RunScanButton repo={repo} />
            {activeScan ? <CancelScanButton scan={activeScan} /> : null}
            <CiInstallButton repo={repo} />
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="h-8"
              disabled={sync.isPending}
              onClick={handleSync}
            >
              <RefreshCw
                aria-hidden="true"
                className={cn("size-3.5", sync.isPending && "animate-spin motion-reduce:animate-none")}
              />
              Sync metadata
            </Button>
            <RemoveRepositoryDialog repo={repo} onRemoved={() => router.replace("/repositories")} />
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>
              <h2 className="text-base leading-6 font-semibold">Repository Metadata</h2>
            </CardTitle>
            <CardDescription className="leading-5">
              Stored repository identity, access URL and synchronization state.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <dl className="flex flex-col gap-3">
              <MetadataField label="Repository ID">
                <span className="font-mono text-xs">{repo.id}</span>
              </MetadataField>
              <MetadataField label="Provider Repository ID">
                <span className="font-mono text-xs tabular-nums">{repo.provider_repo_id}</span>
              </MetadataField>
              <MetadataField label="Owner">{repo.owner}</MetadataField>
              <MetadataField label="Name">{repo.name}</MetadataField>
              <MetadataField label="Full repository name">{repo.full_name}</MetadataField>
              <MetadataField label="Provider">GitHub</MetadataField>
              <MetadataField label="Default branch">
                <span className="inline-flex items-center gap-1.5 font-mono">
                  <GitBranch aria-hidden="true" className="size-3.5 text-muted-foreground" />
                  {repo.default_branch}
                </span>
              </MetadataField>
              <MetadataField label="Clone URL">
                <span className="break-all font-mono text-xs">{repo.clone_url}</span>
              </MetadataField>
              {repo.html_url ? (
                <MetadataField label="GitHub URL">
                  <a
                    href={repo.html_url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 break-all font-mono text-xs underline underline-offset-2"
                  >
                    {repo.html_url}
                    <ExternalLink aria-hidden="true" className="size-3 shrink-0" />
                  </a>
                </MetadataField>
              ) : null}
              <MetadataField label="Connection status">
                <ConnectionStatusBadge status={repo.connection_status} />
              </MetadataField>
              <MetadataField label="Created">
                <span className="tabular-nums">
                  {new Date(repo.created_at).toLocaleString()} (
                  {formatRelative(Date.parse(repo.created_at), now)})
                </span>
              </MetadataField>
              <MetadataField label="Last synced">
                <span className="tabular-nums">
                  {repo.last_synced_at
                    ? `${new Date(repo.last_synced_at).toLocaleString()} (${formatRelative(
                        Date.parse(repo.last_synced_at),
                        now,
                      )})`
                    : "Never"}
                </span>
              </MetadataField>
            </dl>
          </CardContent>
        </Card>

        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <GitCommitHorizontal aria-hidden="true" className="size-4 text-muted-foreground" />
                <h2 className="text-base leading-6 font-semibold">Last Commit</h2>
              </CardTitle>
              <CardDescription className="leading-5">
                Latest commit recorded on the default branch ({repo.default_branch}).
              </CardDescription>
            </CardHeader>
            <CardContent>
              {repo.last_commit ? (
                <dl className="flex flex-col gap-3">
                  <MetadataField label="Commit SHA">
                    <span className="break-all font-mono text-xs">{repo.last_commit.sha}</span>
                  </MetadataField>
                  <MetadataField label="Message">
                    {repo.last_commit.message || "(no commit message)"}
                  </MetadataField>
                  <MetadataField label="Author">
                    {repo.last_commit.author ?? "Unknown"}
                  </MetadataField>
                  <MetadataField label="Committed">
                    <span className="tabular-nums">
                      {repo.last_commit.committed_at
                        ? `${new Date(repo.last_commit.committed_at).toLocaleString()} (${formatRelative(
                            Date.parse(repo.last_commit.committed_at),
                            now,
                          )})`
                        : "Unknown"}
                    </span>
                  </MetadataField>
                </dl>
              ) : (
                <p className="text-sm leading-5 text-muted-foreground">
                  No commits found on the default branch yet.
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>
                <h2 className="text-base leading-6 font-semibold">Last Scan</h2>
              </CardTitle>
              <CardDescription className="leading-5">
                Security scanning status for this repository.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <dl className="flex flex-col gap-3">
                <MetadataField label="Scan status">
                  <ScanStatusBadge
                    status={repo.last_scan_status}
                    cancelRequestedAt={latestScan?.cancel_requested_at}
                    errorCount={latestScan?.counts?.error_count}
                    aiDegraded={isAiDegraded(
                      latestScan?.ai_analysis?.status ?? repo.last_scan_ai_status,
                    )}
                  />
                </MetadataField>
                <MetadataField label="Last scanned commit">
                  <span className="font-mono text-xs">{repo.last_scanned_sha ?? "—"}</span>
                </MetadataField>
                <MetadataField label="Last scanned at">
                  <span className="tabular-nums">
                    {repo.last_scanned_at
                      ? new Date(repo.last_scanned_at).toLocaleString()
                      : "Never scanned"}
                  </span>
                </MetadataField>
              </dl>
            </CardContent>
          </Card>
        </div>
      </div>

      <ScanHistoryCard repositoryId={repo.id} />
    </div>
  );
}
