import { StatusBadge } from "@/components/status-badge";
import type { CredentialMetadata } from "@/lib/api/settings";

export type CredentialState = "configured" | "not_configured" | "reenter";

/** Derives the display state from metadata only (the API never returns a secret value). */
export function credentialState(meta: CredentialMetadata): CredentialState {
  if (meta.configured && meta.status === "undecryptable") return "reenter";
  return meta.configured ? "configured" : "not_configured";
}

export function CredentialStateBadge({ state }: { state: CredentialState }) {
  if (state === "reenter") return <StatusBadge tone="warning">Re-enter required</StatusBadge>;
  if (state === "configured") return <StatusBadge tone="done">Configured</StatusBadge>;
  return <StatusBadge tone="neutral">Not configured</StatusBadge>;
}

export function CredentialStatusBadge({ meta }: { meta: CredentialMetadata }) {
  return <CredentialStateBadge state={credentialState(meta)} />;
}
