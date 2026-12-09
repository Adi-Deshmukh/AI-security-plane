"use client";

import { Workflow } from "lucide-react";
import { useState } from "react";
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
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  type RepositoryOut,
  repositoryErrorMessage,
  useInstallCi,
} from "@/lib/api/repositories";

export const CI_WORKFLOW_PATH = ".github/workflows/aiscp-security.yml";

/** Set up (or reinstall) the GitHub Actions push-scan trigger (quick 261210-1uq). */
export function CiInstallButton({
  repo,
}: {
  repo: Pick<RepositoryOut, "id" | "full_name" | "default_branch" | "ci_status">;
}) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const install = useInstallCi();
  const installed = repo.ci_status === "installed";

  const handleConfirm = () => {
    if (install.isPending) return;
    setError(null);
    install.mutate(repo.id, {
      onSuccess: (result) => {
        setOpen(false);
        toast.success(
          result.workflow === "unchanged"
            ? `Push scans are on for ${repo.full_name}. The trigger token was rotated.`
            : `Push scans are on for ${repo.full_name}.`,
        );
      },
      onError: (err) => {
        setError(repositoryErrorMessage(err, `Couldn't set up push scans for ${repo.full_name}.`));
      },
    });
  };

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setError(null);
      }}
    >
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-8"
        onClick={() => setOpen(true)}
      >
        <Workflow aria-hidden="true" className="size-3.5" />
        {installed ? "Reinstall push scans" : "Set up push scans"}
      </Button>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {installed ? "Reinstall push scans?" : "Set up push scans?"}
          </AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">
            This commits <code className="font-mono text-xs">{CI_WORKFLOW_PATH}</code> to the{" "}
            <span className="font-mono text-xs">{repo.default_branch}</span> branch of{" "}
            {repo.full_name} and stores a trigger token as the repository&apos;s{" "}
            <span className="font-mono text-xs">AISCP_TRIGGER_TOKEN</span> Actions secret. Each push
            to {repo.default_branch} then starts an incremental scan here. The workflow does not
            check out or run your code. {installed ? "Reinstalling rotates the token." : null}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {error ? (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        ) : null}
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction disabled={install.isPending} onClick={handleConfirm}>
            {install.isPending ? "Setting up…" : installed ? "Reinstall" : "Set up push scans"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
