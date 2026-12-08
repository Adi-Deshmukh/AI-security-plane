"use client";

import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { ValidationSummary } from "@/components/repositories/github-connection-card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { repositoryErrorMessage, useValidateGitHubToken } from "@/lib/api/repositories";
import {
  CREDENTIAL_COPY,
  type CredentialMetadata,
  fieldErrorsFrom,
  oneShotSecret,
  saveErrorMessage,
  usePutCredential,
} from "@/lib/api/settings";

import { FormAlert, SettingsCard, SubmitButton } from "./form-bits";
import { SecretField, takeSecretInput } from "./secret-field";

const FIELD = "value";

/** GitHub token card. The token is write-only: the input is never pre-filled and is cleared on submit. */
export function CredentialSection({ meta }: { meta: CredentialMetadata }) {
  const put = usePutCredential(meta.kind);
  const validate = useValidateGitHubToken();
  const copy = CREDENTIAL_COPY[meta.kind];
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [formError, setFormError] = useState<unknown>(null);
  const replacing = meta.configured;
  const canTestConnection = meta.kind === "github_pat" && meta.configured && meta.status === "ok";

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFieldError(null);
    setFormError(null);
    validate.reset();
    const value = takeSecretInput(event.currentTarget, FIELD);
    if (value.trim() === "") {
      // Blank means "unchanged": nothing is sent.
      setFieldError(replacing ? `Paste a new ${copy.noun} to replace it.` : `Paste a ${copy.noun} to save it.`);
      return;
    }
    put.mutate(oneShotSecret(value), {
      onSuccess: () => toast.success(replacing ? copy.replaced : copy.saved),
      onError: (error) => {
        const fields = fieldErrorsFrom(error);
        if (fields[FIELD]) setFieldError(fields[FIELD]);
        else setFormError(error);
      },
    });
  };

  return (
    <SettingsCard
      id="github"
      title="GitHub"
      description="A personal access token used to read repositories and open pull requests in later phases."
      onSubmit={onSubmit}
      footer={
        <div className="flex flex-wrap items-center gap-2">
          <SubmitButton pending={put.isPending}>
            {replacing ? `Replace ${copy.noun}` : `Save ${copy.noun}`}
          </SubmitButton>
          {canTestConnection ? (
            <Button
              type="button"
              variant="outline"
              disabled={validate.isPending}
              onClick={() => validate.mutate()}
            >
              {validate.isPending ? "Testing…" : "Test connection"}
            </Button>
          ) : null}
        </div>
      }
    >
      <FormAlert message={formError ? saveErrorMessage(formError) : null} />
      <SecretField
        id="github-token"
        name={FIELD}
        label="Personal access token"
        meta={meta}
        autoComplete="off"
        error={fieldError}
      />
      {validate.isError ? (
        <Alert variant="destructive">
          <AlertDescription>
            {repositoryErrorMessage(validate.error, "Could not test GitHub connection.")}
          </AlertDescription>
        </Alert>
      ) : null}
      {validate.data ? <ValidationSummary result={validate.data} /> : null}
    </SettingsCard>
  );
}
