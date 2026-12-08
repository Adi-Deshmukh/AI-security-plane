"use client";

import {
  FolderGit2,
  GitBranch,
  GitCommitHorizontal,
  Plus,
  RefreshCw,
  ScanSearch,
  Search,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { PageHeader } from "@/components/page-header";
import { QueryError } from "@/components/query-error";
import { credentialState } from "@/components/settings/status-badge";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  type RepositoryOut,
  repositoryErrorMessage,
  syncOutcome,
  useRemoveRepository,
  useRepositories,
  useSyncRepository,
} from "@/lib/api/repositories";
import { useSettingsOverview } from "@/lib/api/settings";
import { formatRelative, useNow } from "@/lib/relative-time";
import { cn } from "@/lib/utils";

import { DiscoverRepositoriesPanel } from "./discover-repositories-panel";
import { GitHubConnectionCard } from "./github-connection-card";
import {
  ConnectionStatusBadge,
  PermissionBadges,
  ScanStatusBadge,
  VisibilityBadge,
} from "./status-badges";

export function RemoveRepositoryDialog({
  repo,
  onRemoved,
}: {
  repo: RepositoryOut;
  onRemoved?: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const remove = useRemoveRepository();

  const handleConfirm = () => {
    setError(null);
    remove.mutate(repo.id, {
      onSuccess: () => {
        setOpen(false);
        toast.success(`Removed ${repo.full_name}.`);
        onRemoved?.();
      },
      onError: (err) => {
        setError(repositoryErrorMessage(err, `Couldn't remove ${repo.full_name}.`));
      },
    });
  };

  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-8 text-destructive"
        onClick={() => setOpen(true)}
      >
        <Trash2 aria-hidden="true" className="size-3.5" />
        Remove
      </Button>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Remove repository?</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">
            {repo.full_name} will be disconnected from the platform. This does not affect the
            repository on GitHub and is recorded in the audit log.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            className="bg-destructive text-white hover:bg-destructive/90"
            disabled={remove.isPending}
            onClick={handleConfirm}
          >
            {remove.isPending ? "Removing…" : "Remove repository"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

export function ManualScanButton() {
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <span className="inline-flex">
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled
              aria-label="Run scan (scanning not implemented yet)"
            >
              <ScanSearch aria-hidden="true" className="size-3.5" />
              Run scan
            </Button>
          </span>
        }
      />
      <TooltipContent>Security scanning is not implemented yet (planned for Phase 3).</TooltipContent>
    </Tooltip>
  );
}

function RepositoryRow({ repo, now }: { repo: RepositoryOut; now: number }) {
  const sync = useSyncRepository();

  const handleSync = () => {
    sync.mutate(repo.id, {
      onSuccess: (updated) => {
        const outcome = syncOutcome(updated);
        if (outcome.ok) toast.success(outcome.message);
        else toast.error(outcome.message);
      },
      onError: (err) => toast.error(repositoryErrorMessage(err, `Couldn't sync ${repo.full_name}.`)),
    });
  };

  return (
    <li
      data-testid={`repository-row-${repo.id}`}
      className="flex flex-col gap-3 rounded-lg border bg-card p-4"
    >
      <div className="flex flex-col justify-between gap-3 md:flex-row md:items-start">
        <div className="flex min-w-0 flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              href={`/repositories/${repo.id}`}
              className="text-base leading-6 font-semibold hover:underline"
            >
              {repo.full_name}
            </Link>
            <VisibilityBadge isPrivate={repo.is_private} />
            <Badge variant="outline" className="font-normal">
              GitHub
            </Badge>
            <ConnectionStatusBadge status={repo.connection_status} />
            <ScanStatusBadge status={repo.last_scan_status} />
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs leading-4 text-muted-foreground">
            <span className="inline-flex items-center gap-1 font-mono text-foreground">
              <GitBranch aria-hidden="true" className="size-3.5 text-muted-foreground" />
              {repo.default_branch}
            </span>
            <PermissionBadges canRead={repo.can_read} canWrite={repo.can_write} />
            <span className="tabular-nums">
              Added {formatRelative(Date.parse(repo.created_at), now)}
            </span>
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <ManualScanButton />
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
            Sync
          </Button>
          <Link
            href={`/repositories/${repo.id}`}
            className={cn(buttonVariants({ variant: "outline", size: "sm" }), "h-8")}
          >
            Details
          </Link>
          <RemoveRepositoryDialog repo={repo} />
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2 rounded-md bg-muted/40 px-3 py-2 text-xs leading-4">
        <GitCommitHorizontal aria-hidden="true" className="size-3.5 shrink-0 text-muted-foreground" />
        {repo.last_commit ? (
          <>
            <span className="font-mono font-semibold text-foreground">
              {repo.last_commit.sha.slice(0, 7)}
            </span>
            <span className="min-w-0 flex-1 truncate text-foreground">
              {repo.last_commit.message || "(no commit message)"}
            </span>
            {repo.last_commit.author ? (
              <span className="text-muted-foreground">{repo.last_commit.author}</span>
            ) : null}
            {repo.last_commit.committed_at ? (
              <span className="text-muted-foreground tabular-nums">
                {formatRelative(Date.parse(repo.last_commit.committed_at), now)}
              </span>
            ) : null}
          </>
        ) : (
          <span className="text-muted-foreground">No commits on default branch yet.</span>
        )}
      </div>
    </li>
  );
}

export function RepositoriesView() {
  const [search, setSearch] = useState("");
  const [showDiscover, setShowDiscover] = useState(false);
  const now = useNow();

  const settings = useSettingsOverview();
  const repos = useRepositories(search);

  const githubMeta = settings.data?.github;
  const tokenConfigured =
    githubMeta !== undefined && credentialState(githubMeta) === "configured";

  const hasRepos = (repos.data?.total ?? 0) > 0;
  const discoverOpen = showDiscover || (!repos.isPending && !repos.isError && !hasRepos && !search.trim());

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <PageHeader
          title="Repositories"
          description="Validate GitHub access and manage repositories connected to the control plane."
        />
        <Button
          type="button"
          variant={discoverOpen ? "outline" : "default"}
          onClick={() => setShowDiscover((prev) => !prev)}
        >
          <Plus aria-hidden="true" className="size-4" />
          {discoverOpen ? "Hide discovery" : "Add repositories"}
        </Button>
      </div>

      <GitHubConnectionCard githubMeta={githubMeta} loading={settings.isPending} />

      {discoverOpen ? <DiscoverRepositoriesPanel tokenConfigured={tokenConfigured} /> : null}

      <Card>
        <CardHeader className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-col gap-1">
            <CardTitle>
              <h2 className="text-base leading-6 font-semibold">Connected Repositories</h2>
            </CardTitle>
            <CardDescription className="leading-5">
              Repositories registered for security analysis. Manual scanning is disabled until Phase 3.
            </CardDescription>
          </div>
          <div className="relative w-full sm:w-72">
            <Search
              aria-hidden="true"
              className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
            />
            <Input
              type="search"
              aria-label="Search connected repositories"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search repositories..."
              className="pl-9"
            />
          </div>
        </CardHeader>
        <CardContent>
          {repos.isPending ? (
            <div className="flex flex-col gap-3" data-testid="repositories-skeleton">
              <Skeleton className="h-24 w-full" />
              <Skeleton className="h-24 w-full" />
            </div>
          ) : repos.isError ? (
            <QueryError what="repositories" error={repos.error} onRetry={() => void repos.refetch()} />
          ) : repos.data.items.length === 0 ? (
            <div className="flex flex-col items-center gap-2 rounded-md border border-dashed py-12 text-center">
              <FolderGit2 aria-hidden="true" className="size-6 text-muted-foreground" />
              <h3 className="text-base leading-6 font-semibold">
                {search.trim() ? "No matching repositories" : "No repositories connected yet"}
              </h3>
              <p className="max-w-md text-sm leading-5 text-muted-foreground">
                {search.trim()
                  ? "No connected repositories match your current search filter."
                  : "Use the Add GitHub Repositories panel above to discover accessible repositories or import one by owner/name."}
              </p>
            </div>
          ) : (
            <ul className="flex flex-col gap-3">
              {repos.data.items.map((repo) => (
                <RepositoryRow key={repo.id} repo={repo} now={now} />
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
