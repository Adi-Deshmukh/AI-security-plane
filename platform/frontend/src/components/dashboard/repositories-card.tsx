"use client";

import { FolderGit2, GitBranch } from "lucide-react";
import Link from "next/link";

import { QueryError } from "@/components/query-error";
import { ConnectionStatusBadge, ScanStatusBadge } from "@/components/repositories/status-badges";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useRepositories } from "@/lib/api/repositories";
import { cn } from "@/lib/utils";

export function RepositoriesCard() {
  const repos = useRepositories();

  return (
    <Card className="md:col-span-2 xl:col-span-3">
      <CardHeader className="flex flex-row items-center justify-between gap-4">
        <CardTitle>
          <h2 className="text-base leading-6 font-semibold">Repositories</h2>
        </CardTitle>
        <Link href="/repositories" className={cn(buttonVariants({ variant: "link", size: "sm" }), "px-0")}>
          Manage repositories
        </Link>
      </CardHeader>
      <CardContent>
        {repos.isPending ? (
          <div className="flex flex-col gap-2" data-testid="dashboard-repos-skeleton">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : repos.isError ? (
          <QueryError what="repositories" error={repos.error} onRetry={() => void repos.refetch()} />
        ) : repos.data.items.length === 0 ? (
          <div className="flex flex-col items-center gap-2 py-8 text-center">
            <FolderGit2 aria-hidden="true" className="size-6 text-muted-foreground" />
            <h3 className="text-base leading-6 font-semibold">No repositories yet</h3>
            <p className="max-w-md text-sm leading-5 text-muted-foreground">
              Connect GitHub repositories on the Repositories page to inspect branches, commits and permissions.
            </p>
            <Link href="/repositories" className={buttonVariants({ variant: "outline", size: "sm" })}>
              Connect repositories
            </Link>
          </div>
        ) : (
          <ul className="divide-y rounded-md border">
            {repos.data.items.slice(0, 5).map((repo) => (
              <li
                key={repo.id}
                className="flex flex-wrap items-center justify-between gap-3 px-3 py-2.5"
              >
                <div className="flex min-w-0 items-center gap-2">
                  <Link
                    href={`/repositories/${repo.id}`}
                    className="truncate text-sm leading-5 font-semibold hover:underline"
                  >
                    {repo.full_name}
                  </Link>
                  <span className="inline-flex items-center gap-1 font-mono text-xs leading-4 text-muted-foreground">
                    <GitBranch aria-hidden="true" className="size-3" />
                    {repo.default_branch}
                  </span>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <ConnectionStatusBadge status={repo.connection_status} />
                  <ScanStatusBadge status={repo.last_scan_status} />
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
