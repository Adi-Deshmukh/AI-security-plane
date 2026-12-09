"use client";

import { Loader2 } from "lucide-react";
import type { ReactElement } from "react";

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

export function RegenerateFixDialog({
  nextAttempt,
  cap,
  pending,
  onConfirm,
  trigger,
}: {
  nextAttempt: number;
  cap: number;
  pending: boolean;
  onConfirm: () => void;
  trigger: ReactElement;
}) {
  return (
    <AlertDialog>
      <AlertDialogTrigger render={trigger} />
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Regenerate fix?</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">
            This replaces the current proposal with attempt {nextAttempt} of {cap}. The current
            proposal stays in Previous attempts.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={pending}>Keep current proposal</AlertDialogCancel>
          <AlertDialogAction
            disabled={pending}
            onClick={(event) => {
              event.preventDefault();
              onConfirm();
            }}
          >
            {pending ? (
              <>
                <Loader2 aria-hidden="true" className="animate-spin" /> Regenerating…
              </>
            ) : (
              "Regenerate fix"
            )}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
