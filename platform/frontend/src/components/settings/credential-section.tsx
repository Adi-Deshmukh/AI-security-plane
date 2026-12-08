"use client";

import { type FormEvent, useState } from "react";
import { toast } from "sonner";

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
  const copy = CREDENTIAL_COPY[meta.kind];
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [formError, setFormError] = useState<unknown>(null);
  const replacing = meta.configured;

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFieldError(null);
    setFormError(null);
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
        <SubmitButton pending={put.isPending}>
          {replacing ? `Replace ${copy.noun}` : `Save ${copy.noun}`}
        </SubmitButton>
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
    </SettingsCard>
  );
}
