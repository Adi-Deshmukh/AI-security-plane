"use client";

import { Ban } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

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
import { repositoryErrorMessage } from "@/lib/api/repositories";
import { isActiveScan, type ScanOut, useCancelScan } from "@/lib/api/scans";

export function CancelScanButton({
  scan,
}: {
  scan: Pick<ScanOut, "id" | "repository_id" | "status" | "cancel_requested_at">;
}) {
  const [open, setOpen] = useState(false);
  const [requestedScanId, setRequestedScanId] = useState<string | null>(null);
  const inFlightRef = useRef(false);
  const cancel = useCancelScan();

  if (!isActiveScan(scan.status)) {
    return null;
  }

  const isCancelling =
    scan.status === "running" &&
    (Boolean(scan.cancel_requested_at) || requestedScanId === scan.id);

  if (isCancelling) {
    return (
      <Button type="button" variant="outline" size="sm" className="h-8" disabled>
        Cancelling…
      </Button>
    );
  }

  const handleConfirm = () => {
    if (inFlightRef.current || cancel.isPending) return;
    inFlightRef.current = true;
    cancel.mutate(
      { scanId: scan.id, repositoryId: scan.repository_id },
      {
        onSuccess: (res) => {
          setOpen(false);
          if (res.status === 202 || res.scan.status !== "cancelled") {
            setRequestedScanId(scan.id);
            toast.info("Cancellation requested.");
          } else {
            toast.success("Scan cancelled.");
          }
        },
        onError: (err) => {
          setOpen(false);
          toast.error(repositoryErrorMessage(err, "Couldn't cancel scan."));
        },
        onSettled: () => {
          inFlightRef.current = false;
        },
      },
    );
  };

  return (
    <AlertDialog open={open} onOpenChange={setOpen}>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-8 text-destructive"
        disabled={cancel.isPending}
        onClick={() => setOpen(true)}
      >
        <Ban aria-hidden="true" className="size-3.5" />
        Cancel scan
      </Button>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Cancel this scan?</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">
            Pending scans are cancelled immediately. Running scans stop at the next safe point and
            no partial findings are kept.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={cancel.isPending}>Keep running</AlertDialogCancel>
          <AlertDialogAction
            className="bg-destructive text-white hover:bg-destructive/90"
            disabled={cancel.isPending}
            onClick={(e) => {
              e.preventDefault();
              handleConfirm();
            }}
          >
            {cancel.isPending ? "Cancelling…" : "Confirm cancel"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
