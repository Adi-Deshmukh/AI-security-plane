"use client";

import { type FormEvent, useState } from "react";
import { toast } from "sonner";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ApiError } from "@/lib/api/problem";
import {
  type ProviderName,
  type SettingsOverview,
  fieldOnlyErrors,
  oneShotSecret,
  saveErrorMessage,
  useUpdateAIProvider,
} from "@/lib/api/settings";

import { FieldHelp, FieldMessage, FormAlert, SettingsCard, SubmitButton, describedBy } from "./form-bits";
import { PROVIDERS } from "./options";
import { SecretField, takeSecretInput } from "./secret-field";
import { validateBaseUrl, validateModel } from "./validation";

const KEY_FIELD = "api_key";
const PARTIAL_LEAD = "AI settings saved, but the API key couldn't be saved.";
type Errors = Partial<Record<"model" | "base_url" | "api_key", string>>;

/** Amendment 2 partial-failure copy; avoids repeating the backend detail if it is the same sentence. */
function partialFailureMessage(error: ApiError): string {
  const detail = (error.problem?.detail ?? "").replace(PARTIAL_LEAD, "").trim();
  return [PARTIAL_LEAD, detail, "Try again."].filter(Boolean).join(" ");
}

export function AIProviderSection({ data }: { data: SettingsOverview }) {
  const config = data.ai_provider;
  const update = useUpdateAIProvider();
  const [provider, setProvider] = useState<ProviderName>(config?.provider ?? "openai");
  const [model, setModel] = useState(config?.model ?? "");
  const [baseUrl, setBaseUrl] = useState(config?.base_url ?? "");
  const [errors, setErrors] = useState<Errors>({});
  const [formError, setFormError] = useState<{ message: string; requestId: string | null } | null>(null);
  const compatible = provider === "openai_compatible";
  const placeholder = PROVIDERS.find((p) => p.value === provider)?.placeholder;
  const destination = compatible ? baseUrl.trim() : null;
  // The backend drops the stored key when the destination changes without a new key (BE-WR-03).
  const destinationChanged =
    config !== null && (provider !== config.provider || destination !== (config.base_url ?? null));
  const keyAtRisk = data.ai_api_key.configured && destinationChanged;

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    const found: Errors = { model: validateModel(model) ?? undefined };
    if (compatible) found.base_url = validateBaseUrl(baseUrl) ?? undefined;
    setErrors(found);
    if (found.model || found.base_url) return;

    const key = takeSecretInput(event.currentTarget, KEY_FIELD);
    const sendingKey = key.trim() !== "";
    const replacingKey = sendingKey && data.ai_api_key.configured;
    update.mutate(
      {
        provider,
        model: model.trim(),
        base_url: destination,
        api_key: sendingKey ? oneShotSecret(key) : null,
      },
      {
        onSuccess: (saved) => {
          const keyRemoved = !sendingKey && data.ai_api_key.configured && !saved.ai_api_key.configured;
          const keyPart = replacingKey
            ? " AI API key replaced."
            : sendingKey
              ? " AI API key saved."
              : keyRemoved
                ? " AI API key removed because the provider or base URL changed."
                : "";
          toast.success(`AI settings saved.${keyPart}`);
        },
        onError: (error) => {
          if (error instanceof ApiError && error.status === 400 && error.problem?.config_saved === true) {
            setFormError({ message: partialFailureMessage(error), requestId: error.requestId });
            return;
          }
          const rest = fieldOnlyErrors(error);
          if (Object.keys(rest).length > 0) setErrors(rest);
          else setFormError({ message: saveErrorMessage(error), requestId: null });
        },
      },
    );
  };

  return (
    <SettingsCard
      id="ai"
      title="AI provider"
      description="Provider and model used for analysis and remediation in later phases."
      onSubmit={onSubmit}
      footer={<SubmitButton pending={update.isPending}>Save AI settings</SubmitButton>}
    >
      <FormAlert message={formError?.message ?? null} requestId={formError?.requestId} />
      <div className="flex flex-col gap-2">
        <Label id="ai-provider-label">Provider</Label>
        <Select
          items={PROVIDERS.map(({ value, label }) => ({ value, label }))}
          value={provider}
          onValueChange={(value) => value && setProvider(value as ProviderName)}
        >
          <SelectTrigger aria-labelledby="ai-provider-label" className="h-9 w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {PROVIDERS.map((p) => (
              <SelectItem key={p.value} value={p.value}>
                {p.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="ai-model">Model</Label>
        <Input
          id="ai-model"
          className="font-mono"
          value={model}
          placeholder={placeholder}
          spellCheck={false}
          autoComplete="off"
          onChange={(e) => setModel(e.target.value)}
          aria-invalid={errors.model ? true : undefined}
          aria-describedby={describedBy(errors.model && "ai-model-error")}
        />
        <FieldMessage id="ai-model-error">{errors.model}</FieldMessage>
      </div>
      {compatible ? (
        <div className="flex flex-col gap-2">
          <Label htmlFor="ai-base-url">Base URL</Label>
          <Input
            id="ai-base-url"
            type="url"
            className="font-mono"
            value={baseUrl}
            placeholder="http://localhost:11434/v1"
            spellCheck={false}
            autoComplete="off"
            onChange={(e) => setBaseUrl(e.target.value)}
            aria-invalid={errors.base_url ? true : undefined}
            aria-describedby={describedBy("ai-base-url-help", errors.base_url && "ai-base-url-error")}
          />
          <FieldHelp id="ai-base-url-help">Must use https, or http on localhost / 127.0.0.1.</FieldHelp>
          <FieldMessage id="ai-base-url-error">{errors.base_url}</FieldMessage>
        </div>
      ) : null}
      <SecretField
        id="ai-api-key"
        name={KEY_FIELD}
        label="API key"
        meta={data.ai_api_key}
        autoComplete="new-password"
        error={errors.api_key}
      />
      {keyAtRisk ? (
        <FieldHelp id="ai-api-key-destination-help">
          Changing the provider or base URL removes the stored API key unless you enter it again.
        </FieldHelp>
      ) : null}
    </SettingsCard>
  );
}
