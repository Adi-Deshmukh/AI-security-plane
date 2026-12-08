"use client";

import { GitBranch, Loader2, Plus, RefreshCw, Search } from "lucide-react";
import Link from "next/link";
import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { QueryError } from "@/components/query-error";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import {
  type GitHubRepositoryCandidateOut,
  parseManualRepositoryInput,
  repositoryErrorMessage,
  useAddRepository,
  useAvailableGitHubRepositories,
} from "@/lib/api/repositories";
import { cn } from "@/lib/utils";

import { PermissionBadges, VisibilityBadge } from "./status-badges";

export function DiscoverRepositoriesPanel({ tokenConfigured }: { tokenConfigured: boolean }) {
  const [search, setSearch] = useState("");
  const [manualInput, setManualInput] = useState("");
  const [manualError, setManualError] = useState<string | null>(null);
  const [pendingRepoId, setPendingRepoId] = useState<number | null>(null);

  const available = useAvailableGitHubRepositories(tokenConfigured, search);
  const addRepo = useAddRepository();

  const handleAddCandidate = (candidate: GitHubRepositoryCandidateOut) => {
    setManualError(null);
    setPendingRepoId(candidate.provider_repo_id);
    addRepo.mutate(
      { provider: "github", provider_repo_id: candidate.provider_repo_id },
      {
        onSuccess: (created) => {
          toast.success(`Added ${created.full_name}.`);
        },
        onError: (err) => {
          toast.error(repositoryErrorMessage(err, `Couldn't add ${candidate.full_name}.`));
        },
        onSettled: () => setPendingRepoId(null),
      },
    );
  };

  const handleManualSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setManualError(null);
    const parsed = parseManualRepositoryInput(manualInput);
    if (!parsed.ok) {
      setManualError(parsed.error);
      return;
    }
    addRepo.mutate(parsed.body, {
      onSuccess: (created) => {
        setManualInput("");
        toast.success(`Added ${created.full_name}.`);
      },
      onError: (err) => {
        setManualError(repositoryErrorMessage(err, "Couldn't add repository."));
      },
    });
  };

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-1">
          <CardTitle>
            <h2 className="text-base leading-6 font-semibold">Add GitHub Repositories</h2>
          </CardTitle>
          <CardDescription className="leading-5">
            Discover repositories accessible to your token or import one by owner/name or GitHub HTTPS clone URL.
          </CardDescription>
        </div>
        {tokenConfigured ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={available.isFetching}
            onClick={() => void available.refetch()}
          >
            <RefreshCw
              aria-hidden="true"
              className={cn(
                "size-4",
                available.isFetching && "animate-spin motion-reduce:animate-none",
              )}
            />
            Refresh GitHub list
          </Button>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        {!tokenConfigured ? (
          <p className="text-sm leading-5 text-muted-foreground">
            Configure a valid GitHub token in{" "}
            <Link href="/settings#github" className="underline underline-offset-2">
              Settings
            </Link>{" "}
            to retrieve accessible repositories.
          </p>
        ) : (
          <>
            <form onSubmit={handleManualSubmit} noValidate className="flex flex-col gap-2">
              <Label htmlFor="manual-repo-input">Import by repository name or GitHub HTTPS URL</Label>
              <div className="flex flex-col gap-2 sm:flex-row">
                <Input
                  id="manual-repo-input"
                  value={manualInput}
                  onChange={(e) => {
                    setManualInput(e.target.value);
                    if (manualError) setManualError(null);
                  }}
                  placeholder="owner/repository or https://github.com/owner/repository.git"
                  className="font-mono"
                  aria-invalid={manualError ? true : undefined}
                />
                <Button type="submit" disabled={addRepo.isPending && pendingRepoId === null}>
                  {addRepo.isPending && pendingRepoId === null ? (
                    <>
                      <Loader2 aria-hidden="true" className="size-4 animate-spin motion-reduce:animate-none" />
                      Adding…
                    </>
                  ) : (
                    <>
                      <Plus aria-hidden="true" className="size-4" />
                      Import repository
                    </>
                  )}
                </Button>
              </div>
              {manualError ? (
                <p role="alert" className="text-xs leading-4 text-destructive">
                  {manualError}
                </p>
              ) : null}
            </form>

            <div className="flex flex-col gap-3">
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="github-discover-search">Accessible GitHub repositories</Label>
                <div className="relative">
                  <Search
                    aria-hidden="true"
                    className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted-foreground"
                  />
                  <Input
                    id="github-discover-search"
                    type="search"
                    value={search}
                    onChange={(e) => setSearch(e.target.value)}
                    placeholder="Search accessible GitHub repositories..."
                    className="pl-9"
                  />
                </div>
              </div>

              {available.isPending ? (
                <div className="flex flex-col gap-2" data-testid="discover-skeleton">
                  <Skeleton className="h-14 w-full" />
                  <Skeleton className="h-14 w-full" />
                </div>
              ) : available.isError ? (
                <Alert variant="destructive">
                  <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
                    <span>
                      {repositoryErrorMessage(
                        available.error,
                        "Couldn't load accessible GitHub repositories.",
                      )}
                    </span>
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => void available.refetch()}
                      >
                        Retry loading
                      </Button>
                      <Link
                        href="/settings#github"
                        className={cn(buttonVariants({ variant: "link", size: "sm" }), "px-0")}
                      >
                        Settings
                      </Link>
                    </div>
                  </AlertDescription>
                </Alert>
              ) : available.data.items.length === 0 ? (
                <div className="rounded-md border border-dashed p-6 text-center text-sm leading-5 text-muted-foreground">
                  {search.trim()
                    ? "No accessible GitHub repositories match your search."
                    : "No repositories were returned for this token."}
                </div>
              ) : (
                <ul className="divide-y rounded-md border">
                  {available.data.items.map((repo) => {
                    const addingThis = addRepo.isPending && pendingRepoId === repo.provider_repo_id;
                    return (
                      <li
                        key={repo.provider_repo_id}
                        className="flex flex-col justify-between gap-3 p-3 sm:flex-row sm:items-center"
                      >
                        <div className="flex min-w-0 flex-col gap-1">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="truncate text-sm leading-5 font-semibold">
                              {repo.full_name}
                            </span>
                            <VisibilityBadge isPrivate={repo.is_private} />
                            <span className="inline-flex items-center gap-1 font-mono text-xs leading-4 text-muted-foreground">
                              <GitBranch aria-hidden="true" className="size-3" />
                              {repo.default_branch}
                            </span>
                          </div>
                          <PermissionBadges canRead={repo.can_read} canWrite={repo.can_write} />
                        </div>
                        <div className="shrink-0">
                          {repo.already_added ? (
                            <Badge variant="secondary" className="font-normal">
                              Added
                            </Badge>
                          ) : (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={!repo.can_read || addingThis}
                              onClick={() => handleAddCandidate(repo)}
                            >
                              {addingThis ? (
                                <>
                                  <Loader2
                                    aria-hidden="true"
                                    className="size-4 animate-spin motion-reduce:animate-none"
                                  />
                                  Adding…
                                </>
                              ) : (
                                <>
                                  <Plus aria-hidden="true" className="size-4" />
                                  Add
                                </>
                              )}
                            </Button>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export { QueryError };
