"use client";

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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  CREDENTIAL_COPY,
  type CredentialMetadata,
  saveErrorMessage,
  useRemoveCredential,
} from "@/lib/api/settings";
import { formatRelative, useNow } from "@/lib/relative-time";

import { FieldMessage, FormAlert, describedBy } from "./form-bits";
import { CredentialStateBadge, credentialState } from "./status-badge";

function RemoveCredential({ meta }: { meta: CredentialMetadata }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const remove = useRemoveCredential(meta.kind);
  const copy = CREDENTIAL_COPY[meta.kind];

  const confirm = () => {
    setError(null);
    remove.mutate(undefined, {
      onSuccess: () => {
        setOpen(false);
        toast.success(copy.removed);
      },
      onError: (err) => setError(err),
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
        Remove
      </Button>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{copy.removeTitle}</AlertDialogTitle>
          <AlertDialogDescription className="text-foreground">{copy.removeBody}</AlertDialogDescription>
        </AlertDialogHeader>
        <FormAlert message={error ? saveErrorMessage(error) : null} />
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            className="bg-destructive text-white hover:bg-destructive/90"
            disabled={remove.isPending} onClick={confirm}>
            {copy.noun === "token" ? "Remove token" : "Remove key"}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

/**
 * Write-only secret input: status badge, last-updated metadata, Remove, and an uncontrolled
 * password input that is never pre-filled. The parent reads it from the form on submit.
 */
export function SecretField({
  id,
  name,
  label,
  meta,
  autoComplete,
  error,
}: {
  id: string;
  name: string;
  label: string;
  meta: CredentialMetadata;
  autoComplete: "off" | "new-password";
  error?: string | null;
}) {
  const now = useNow();
  const state = credentialState(meta);
  const noun = CREDENTIAL_COPY[meta.kind].noun;
  const placeholder =
    state === "reenter"
      ? `Paste the ${noun} again`
      : state === "configured"
        ? `Leave blank to keep the current ${noun}`
        : `Paste your ${noun}`;
  const errorId = `${id}-error`;

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Label htmlFor={id}>{label}</Label>
        <CredentialStateBadge state={state} />
        {meta.updated_at && state === "configured" ? (
          <span className="text-xs leading-4 text-muted-foreground tabular-nums">
            Last updated {formatRelative(Date.parse(meta.updated_at), now)}
          </span>
        ) : null}
        {meta.configured ? (
          <span className="ml-auto">
            <RemoveCredential meta={meta} />
          </span>
        ) : null}
      </div>
      {state === "reenter" ? (
        <Alert variant="warning">
          <AlertDescription>
            {`This ${noun} can't be decrypted with the current encryption keys. Paste it again to restore it.`}
          </AlertDescription>
        </Alert>
      ) : null}
      <Input
        id={id}
        name={name}
        type="password"
        autoComplete={autoComplete}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        placeholder={placeholder}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy(error && errorId)}
      />
      <FieldMessage id={errorId}>{error}</FieldMessage>
    </div>
  );
}

/** Reads and clears a secret input in one step so the value only lives in the request body. */
export function takeSecretInput(form: HTMLFormElement, name: string): string {
  const input = form.elements.namedItem(name);
  if (!(input instanceof HTMLInputElement)) return "";
  const value = input.value;
  input.value = "";
  return value;
}
