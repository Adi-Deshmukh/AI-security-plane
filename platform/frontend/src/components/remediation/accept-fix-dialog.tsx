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

export function AcceptFixDialog({
  attemptNumber,
  pending,
  onConfirm,
  trigger,
}: {
  attemptNumber: number;
  pending: boolean;
  onConfirm: () => void;
  trigger: ReactElement;
}) {
  return (
    <AlertDialog>
      <AlertDialogTrigger render={trigger} />
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Accept this fix?</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">
            This records your approval of attempt {attemptNumber}. It does not change your
            repository or open a pull request. No sandbox or runtime validation was performed.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={pending}>Keep reviewing</AlertDialogCancel>
          <AlertDialogAction
            disabled={pending}
            onClick={(event) => {
              event.preventDefault();
              onConfirm();
            }}
          >
            {pending ? (
              <>
                <Loader2 aria-hidden="true" className="animate-spin" /> Accepting…
              </>
            ) : (
              "Accept fix"
            )}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
