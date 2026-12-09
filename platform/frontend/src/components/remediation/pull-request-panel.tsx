"use client";

import {
  ExternalLink,
  GitMerge,
  GitPullRequest,
  GitPullRequestClosed,
  Loader2,
  RefreshCw,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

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
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  pullRequestErrorMessage,
  useClosePullRequest,
  useCreatePullRequest,
  useMergePullRequest,
  usePullRequest,
  useRefreshPullRequest,
  type PullRequestOut,
} from "@/lib/api/pull-requests";

function ConfirmDialog({
  title,
  description,
  confirmLabel,
  pendingLabel,
  pending,
  onConfirm,
  trigger,
}: {
  title: string;
  description: string;
  confirmLabel: string;
  pendingLabel: string;
  pending: boolean;
  onConfirm: (close: () => void) => void;
  trigger: React.ReactElement;
}) {
  const [open, setOpen] = useState(false);
  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <AlertDialogTrigger render={trigger} />
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">{description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={pending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            disabled={pending}
            onClick={(event) => {
              event.preventDefault();
              onConfirm(() => setOpen(false));
            }}
          >
            {pending ? (
              <>
                <Loader2 aria-hidden="true" className="animate-spin" /> {pendingLabel}
              </>
            ) : (
              confirmLabel
            )}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function PrLink({ pr }: { pr: PullRequestOut }) {
  return (
    <a
      href={pr.pr_url}
      target="_blank"
      rel="noopener noreferrer"
      className="inline-flex items-center gap-1 text-sm font-semibold underline underline-offset-2"
    >
      Pull request #{pr.pr_number}
      <ExternalLink aria-hidden="true" className="size-3.5" />
    </a>
  );
}

/** Branch / PR / merge controls for an accepted remediation (quick 261209-u41). */
export function PullRequestPanel({ remediationId }: { remediationId: string }) {
  const query = usePullRequest(remediationId);
  const create = useCreatePullRequest(remediationId);
  const merge = useMergePullRequest(remediationId);
  const refresh = useRefreshPullRequest(remediationId);
  const close = useClosePullRequest(remediationId);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refreshedOnce = useRef(false);
  const pending = create.isPending || merge.isPending || refresh.isPending || close.isPending;

  const pr = query.data ?? null;

  // Pick up a merge or close done on GitHub once when an open PR is shown.
  const refreshMutate = refresh.mutate;
  useEffect(() => {
    if (pr?.status === "open" && !refreshedOnce.current) {
      refreshedOnce.current = true;
      refreshMutate(undefined, { onError: () => undefined });
    }
  }, [pr?.status, refreshMutate]);

  const run = (
    mutation: typeof create,
    action: string,
    success: (data: PullRequestOut) => string,
    close?: () => void,
  ) => {
    setError(null);
    mutation.mutate(undefined, {
      onSettled: () => close?.(),
      onSuccess: (data) => {
        setNotice(data.notice ?? null);
        toast.success(success(data));
      },
      onError: (err) => {
        const message = pullRequestErrorMessage(err, action);
        setError(message);
        toast.error(message);
      },
    });
  };

  const createButton = (label: string, variant: "default" | "outline" = "default") => (
    <ConfirmDialog
      title="Create a pull request?"
      description={
        "The platform creates a new branch from the latest default branch, commits only this " +
        "reviewed patch at the scanned location, and opens a pull request. Nothing is merged " +
        "until you press Merge. No sandbox or runtime validation was performed."
      }
      confirmLabel="Create pull request"
      pendingLabel="Creating…"
      pending={create.isPending}
      onConfirm={(close) =>
        run(
          create,
          "create the pull request",
          (d) => `Pull request #${d.pr_number} opened.`,
          close,
        )
      }
      trigger={
        <Button type="button" variant={variant} size="sm" className="h-8" disabled={pending}>
          <GitPullRequest aria-hidden="true" className="size-3.5" /> {label}
        </Button>
      }
    />
  );

  const body = () => {
    if (query.isPending) return <Skeleton className="h-8 w-48" />;
    if (query.isError) {
      return (
        <p className="text-sm text-muted-foreground">
          Couldn&apos;t load the pull request status.
        </p>
      );
    }
    if (pr === null) {
      return (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <p className="inline-flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 aria-hidden="true" className="size-3.5 animate-spin" />
            Accepted. The platform is opening the pull request automatically.
          </p>
          {createButton("Open now", "outline")}
        </div>
      );
    }
    if (pr.status === "merged") {
      return (
        <div className="flex flex-col gap-1 text-sm">
          <span className="inline-flex items-center gap-2 font-semibold">
            <GitMerge aria-hidden="true" className="size-4 text-status-ok" />
            Merged into {pr.base_branch}
            {pr.merge_commit_sha !== null && (
              <span className="font-mono text-xs text-muted-foreground">
                {pr.merge_commit_sha.slice(0, 7)}
              </span>
            )}
          </span>
          <span className="text-xs text-muted-foreground">
            <PrLink pr={pr} />{" "}
            {pr.branch_deleted
              ? `· branch ${pr.branch_name} deleted`
              : `· branch ${pr.branch_name} not deleted yet`}
          </span>
        </div>
      );
    }
    if (pr.status === "closed") {
      return (
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <span className="inline-flex items-center gap-2 text-sm">
            <GitPullRequestClosed aria-hidden="true" className="size-4 text-muted-foreground" />
            <PrLink pr={pr} /> was closed without merging. The platform won&apos;t reopen it.
          </span>
          {createButton("Create new pull request", "outline")}
        </div>
      );
    }
    return (
      <div className="flex flex-col gap-3">
        <div className="flex flex-col gap-1 text-sm">
          <span className="inline-flex items-center gap-2">
            <GitPullRequest aria-hidden="true" className="size-4 text-status-ok" />
            <PrLink pr={pr} /> is open
          </span>
          <span className="font-mono text-xs break-all text-muted-foreground">
            {pr.branch_name} → {pr.base_branch}
          </span>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="h-8"
            disabled={pending}
            onClick={() => run(refresh, "refresh the pull request", () => "Status refreshed.")}
          >
            {refresh.isPending ? (
              <Loader2 aria-hidden="true" className="animate-spin" />
            ) : (
              <RefreshCw aria-hidden="true" className="size-3.5" />
            )}{" "}
            Refresh status
          </Button>
          <ConfirmDialog
            title={`Close pull request #${pr.pr_number} without merging?`}
            description={
              `This closes the pull request on GitHub and deletes ${pr.branch_name}. ` +
              "The finding stays open and the platform won't open this fix again."
            }
            confirmLabel="Close pull request"
            pendingLabel="Closing…"
            pending={close.isPending}
            onConfirm={(done) =>
              run(
                close,
                "close the pull request",
                (d) =>
                  d.status === "merged"
                    ? `Pull request #${d.pr_number} was already merged on GitHub.`
                    : `Pull request #${d.pr_number} closed.`,
                done,
              )
            }
            trigger={
              <Button type="button" variant="outline" size="sm" className="h-8" disabled={pending}>
                <GitPullRequestClosed aria-hidden="true" className="size-3.5" /> Close
              </Button>
            }
          />
          <ConfirmDialog
            title={`Merge pull request #${pr.pr_number}?`}
            description={
              `This squash-merges ${pr.branch_name} into ${pr.base_branch} only if the pull ` +
              "request still contains exactly the commit the platform created, then deletes the " +
              "branch. If the default branch changed under this fix, the pull request is rebuilt " +
              "on the latest code for you to review first."
            }
            confirmLabel="Merge"
            pendingLabel="Merging…"
            pending={merge.isPending}
            onConfirm={(close) =>
              run(
                merge,
                "merge the pull request",
                (d) =>
                  d.status === "merged" ? `Pull request #${d.pr_number} merged.` : "Review needed.",
                close,
              )
            }
            trigger={
              <Button type="button" size="sm" className="h-8" disabled={pending}>
                <GitMerge aria-hidden="true" className="size-3.5" /> Merge
              </Button>
            }
          />
        </div>
      </div>
    );
  };

  return (
    <section className="flex flex-col gap-3" aria-labelledby="pull-request-heading">
      <Separator />
      <h3 id="pull-request-heading" className="text-xs font-semibold text-muted-foreground">
        Pull request
      </h3>
      {body()}
      {notice !== null && (
        <Alert>
          <AlertDescription>{notice}</AlertDescription>
        </Alert>
      )}
      {error !== null && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
    </section>
  );
}
