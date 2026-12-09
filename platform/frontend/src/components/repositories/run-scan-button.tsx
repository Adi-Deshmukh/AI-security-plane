"use client";

import { ChevronDown, ScanSearch } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { type RepositoryOut, repositoryErrorMessage } from "@/lib/api/repositories";
import { isActiveScan, type ScanMode, useTriggerScan } from "@/lib/api/scans";

export const INCREMENTAL_HELPER_COPY =
  "Scans files changed since the last completed scan; runs a full scan if there is none";

export function RunScanButton({
  repo,
}: {
  repo: Pick<RepositoryOut, "id" | "full_name" | "can_read" | "last_scan_status">;
}) {
  const trigger = useTriggerScan(repo.id);

  const disabledReason = !repo.can_read
    ? "The configured token can't read this repository"
    : isActiveScan(repo.last_scan_status)
      ? "Scan in progress"
      : null;

  if (disabledReason) {
    return (
      <Tooltip>
        <TooltipTrigger
          render={
            <span className="inline-flex">
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8"
                disabled
                aria-label={`Run scan (${disabledReason})`}
              >
                <ScanSearch aria-hidden="true" className="size-3.5" />
                Run scan
              </Button>
            </span>
          }
        />
        <TooltipContent>{disabledReason}</TooltipContent>
      </Tooltip>
    );
  }

  const startScan = (mode: ScanMode) => {
    trigger.mutate(
      { mode },
      {
        onSuccess: (res) => {
          if (res.created) {
            toast.success(`Scan queued for ${repo.full_name}.`);
          } else {
            toast.info(`A scan is already in progress for ${repo.full_name}.`);
          }
        },
        onError: (err) => {
          toast.error(repositoryErrorMessage(err, `Couldn't start scan for ${repo.full_name}.`));
        },
      },
    );
  };

  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-8"
            disabled={trigger.isPending}
          >
            <ScanSearch aria-hidden="true" className="size-3.5" />
            {trigger.isPending ? "Queuing…" : "Run scan"}
            <ChevronDown aria-hidden="true" className="size-3.5 text-muted-foreground" />
          </Button>
        }
      />
      <DropdownMenuContent align="end" className="w-72">
        <DropdownMenuItem
          className="flex flex-col items-start gap-0.5 py-2"
          onClick={() => startScan("full")}
        >
          <span className="text-sm font-semibold text-foreground">Full scan</span>
          <span className="text-xs text-muted-foreground">
            Scans all eligible files on the default branch.
          </span>
        </DropdownMenuItem>
        <DropdownMenuItem
          className="flex flex-col items-start gap-0.5 py-2"
          onClick={() => startScan("incremental")}
        >
          <span className="text-sm font-semibold text-foreground">Incremental scan</span>
          <span className="text-xs text-muted-foreground">{INCREMENTAL_HELPER_COPY}</span>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
