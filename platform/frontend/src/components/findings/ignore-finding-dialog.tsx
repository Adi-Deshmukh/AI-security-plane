"use client";

import { EyeOff } from "lucide-react";
import { useState } from "react";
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
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useIgnoreFinding } from "@/lib/api/findings";
import { repositoryErrorMessage } from "@/lib/api/repositories";

const MIN_REASON_LEN = 3;
const MAX_REASON_LEN = 500;

export function IgnoreFindingDialog({
  findingId,
  ruleName,
}: {
  findingId: string;
  ruleName: string;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const ignore = useIgnoreFinding(findingId);

  const trimmed = reason.trim();
  const tooLong = trimmed.length > MAX_REASON_LEN;
  const tooShort = trimmed.length > 0 && trimmed.length < MIN_REASON_LEN;
  const valid = trimmed.length >= MIN_REASON_LEN && !tooLong;

  const fieldError = tooLong
    ? `Reason must be ${MAX_REASON_LEN} characters or fewer (${trimmed.length}/${MAX_REASON_LEN}).`
    : tooShort
      ? `Enter at least ${MIN_REASON_LEN} characters.`
      : null;

  const handleSubmit = () => {
    if (!valid || ignore.isPending) return;
    ignore.mutate(
      { reason: trimmed },
      {
        onSuccess: () => {
          setOpen(false);
          setReason("");
          toast.success("Finding ignored.");
        },
        onError: (err) => {
          toast.error(repositoryErrorMessage(err, "Couldn't ignore finding."));
        },
      },
    );
  };

  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setReason("");
      }}
    >
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="h-8"
        onClick={() => setOpen(true)}
      >
        <EyeOff aria-hidden="true" className="size-3.5" />
        Ignore finding
      </Button>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Ignore finding?</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">
            Ignoring <span className="font-semibold">{ruleName}</span> hides it from active triage
            without affecting future scanner detection. A reason is required and recorded in finding
            history.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="ignore-reason-textarea" className="text-sm font-semibold">
            Reason (required, 3–500 characters)
          </Label>
          <Textarea
            id="ignore-reason-textarea"
            aria-label="Ignore reason"
            aria-invalid={fieldError ? "true" : undefined}
            placeholder="e.g. Verified test fixture key; not a live credential."
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          {fieldError ? (
            <p className="text-xs text-destructive" role="alert">
              {fieldError}
            </p>
          ) : (
            <p className="text-xs text-muted-foreground tabular-nums">
              {trimmed.length}/{MAX_REASON_LEN} characters
            </p>
          )}
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={ignore.isPending}>Cancel</AlertDialogCancel>
          <AlertDialogAction
            disabled={!valid || ignore.isPending}
            onClick={(e) => {
              e.preventDefault();
              handleSubmit();
            }}
          >
            {ignore.isPending ? "Saving…" : "Confirm ignore"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
