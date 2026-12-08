"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, unwrap } from "./client";
import { ApiError } from "./problem";
import type { components } from "./schema";

type Schemas = components["schemas"];
export type SettingsOverview = Schemas["SettingsOverview"];
export type CredentialMetadata = Schemas["CredentialMetadata"];
export type CredentialKind = CredentialMetadata["kind"];
export type ProviderName = Schemas["AIProviderConfigUpdate"]["provider"];
export type SeverityName = Schemas["ScanningPreferencesUpdate"]["min_severity"];
export type ScannerCategory = Schemas["ScanningPreferencesUpdate"]["enabled_categories"][number];
export type ScanningUpdate = Schemas["ScanningPreferencesUpdate"];

/** The only query key for settings data. Never put a secret (or anything derived from one) in it. */
export const SETTINGS_KEY = ["settings"] as const;

/**
 * A secret that can be read exactly once. TanStack Query keeps mutation `variables` in its
 * mutation cache; passing this wrapper instead of the raw string means the cached variables
 * hold nothing once the request body has been built.
 */
export interface OneShotSecret {
  take(): string;
}

export function oneShotSecret(value: string): OneShotSecret {
  let held: string | null = value;
  return {
    take() {
      const out = held ?? "";
      held = null;
      return out;
    },
  };
}

async function fetchOverview(): Promise<SettingsOverview> {
  return unwrap(api.GET("/api/v1/settings"));
}

export function useSettingsOverview() {
  return useQuery({ queryKey: SETTINGS_KEY, queryFn: fetchOverview });
}

// gcTime 0: finished mutations (and their variables) are dropped from the cache immediately.
const MUTATION_GC = 0;

export function usePutCredential(kind: CredentialKind) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: MUTATION_GC,
    mutationFn: (secret: OneShotSecret) =>
      unwrap(
        api.PUT("/api/v1/settings/credentials/{kind}", {
          params: { path: { kind } },
          body: { value: secret.take() },
        }),
      ),
    onSettled: () => queryClient.invalidateQueries({ queryKey: SETTINGS_KEY }),
  });
}

export function useRemoveCredential(kind: CredentialKind) {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: MUTATION_GC,
    mutationFn: async () => {
      await unwrap(
        api.DELETE("/api/v1/settings/credentials/{kind}", { params: { path: { kind } } }),
      );
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: SETTINGS_KEY }),
  });
}

export interface AIProviderInput {
  provider: ProviderName;
  model: string;
  base_url: string | null;
  /** null = keep the stored key unchanged. */
  api_key: OneShotSecret | null;
}

export function useUpdateAIProvider() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: MUTATION_GC,
    mutationFn: (input: AIProviderInput) => {
      const key = input.api_key?.take() ?? "";
      return unwrap(
        api.PUT("/api/v1/settings/ai-provider", {
          body: {
            provider: input.provider,
            model: input.model,
            base_url: input.base_url,
            api_key: key === "" ? null : key,
          },
        }),
      );
    },
    // Also on error: a 400 partial failure means the config itself was saved.
    onSettled: () => queryClient.invalidateQueries({ queryKey: SETTINGS_KEY }),
  });
}

export function useUpdateScanning() {
  const queryClient = useQueryClient();
  return useMutation({
    gcTime: MUTATION_GC,
    mutationFn: (input: ScanningUpdate) =>
      unwrap(api.PUT("/api/v1/settings/scanning", { body: input })),
    onSettled: () => queryClient.invalidateQueries({ queryKey: SETTINGS_KEY }),
  });
}

// --- Copy (UI-SPEC + Amendment 1) -----------------------------------------------------------

export const CREDENTIAL_COPY: Record<
  CredentialKind,
  {
    noun: "token" | "key";
    saved: string;
    replaced: string;
    removed: string;
    removeTitle: string;
    removeBody: string;
  }
> = {
  github_pat: {
    noun: "token",
    saved: "GitHub token saved.",
    replaced: "GitHub token replaced.",
    removed: "GitHub token removed.",
    removeTitle: "Remove GitHub token?",
    removeBody:
      "The stored token is deleted. Features that use GitHub stop working until you add a new one. This is recorded in the audit log.",
  },
  ai_api_key: {
    noun: "key",
    saved: "AI API key saved.",
    replaced: "AI API key replaced.",
    removed: "AI API key removed.",
    removeTitle: "Remove AI API key?",
    removeBody:
      "The stored key is deleted. AI analysis stops working until you add a new one. This is recorded in the audit log.",
  },
};

export const SESSION_EXPIRED_COPY = "Your session has expired. Log in again to continue.";

/** Non-field error text for a failed save (UI-SPEC "Save failure (generic)"). */
export function saveErrorMessage(error: unknown): string {
  if (error instanceof ApiError && error.status === 403) return SESSION_EXPIRED_COPY;
  if (error instanceof ApiError && error.status === 409) {
    return "Couldn't save because another save happened at the same time. Try again.";
  }
  const detail = error instanceof ApiError ? (error.problem?.detail ?? "") : "";
  const requestId = error instanceof ApiError ? error.requestId : null;
  const tail = requestId
    ? `Try again; if it keeps failing, check the backend logs for request ${requestId}.`
    : "Try again; if it keeps failing, check the backend logs.";
  return ["Couldn't save.", detail, tail].filter(Boolean).join(" ");
}

/**
 * Maps a 422 problem's `errors: [{loc, msg}]` to field names (`loc[1]` under `body`).
 * Errors reported at the body itself are returned under the `_form` key.
 */
export function fieldErrorsFrom(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError) || error.status !== 422) return {};
  const raw = error.problem?.errors;
  if (!Array.isArray(raw)) return {};
  const out: Record<string, string> = {};
  for (const item of raw as Array<{ loc?: unknown; msg?: unknown }>) {
    const loc = Array.isArray(item.loc) ? item.loc : [];
    const field = loc[0] === "body" && typeof loc[1] === "string" ? loc[1] : "_form";
    if (!(field in out)) out[field] = typeof item.msg === "string" ? item.msg : "Invalid value.";
  }
  return out;
}

/** Field-level 422 errors only (drops the body-level `_form` entry). */
export function fieldOnlyErrors(error: unknown): Record<string, string> {
  return Object.fromEntries(Object.entries(fieldErrorsFrom(error)).filter(([key]) => key !== "_form"));
}
