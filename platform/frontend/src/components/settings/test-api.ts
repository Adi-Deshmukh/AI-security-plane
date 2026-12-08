import { vi } from "vitest";

import { overview } from "@/components/dashboard/fixtures";
import type { CredentialKind, SettingsOverview } from "@/lib/api/settings";
import { jsonResponse } from "@/test-utils";

export interface RecordedCall {
  method: string;
  path: string;
  body: string;
}

type Handler = (body: string, state: SettingsOverview) => Response | undefined;

const NOW = "2026-12-08T12:00:00Z";
const CREDENTIAL_PATH = /^\/api\/v1\/settings\/credentials\/(github_pat|ai_api_key)$/;

function credentialField(kind: CredentialKind): "github" | "ai_api_key" {
  return kind === "github_pat" ? "github" : "ai_api_key";
}

/**
 * In-memory fake of the settings API. Stores only metadata, never a value, exactly like the
 * real backend. `overrides` keyed "METHOD /path" may return a Response to short-circuit.
 */
export function fakeSettingsApi(
  initial: SettingsOverview = overview(),
  overrides: Record<string, Handler> = {},
) {
  let state: SettingsOverview = structuredClone(initial);
  const calls: RecordedCall[] = [];

  const fetchMock = vi.fn(async (request: Request) => {
    const path = new URL(request.url).pathname;
    const method = request.method.toUpperCase();
    const body = method === "GET" || method === "DELETE" ? "" : await request.text();
    calls.push({ method, path, body });

    const override = overrides[`${method} ${path}`]?.(body, state);
    if (override) return override;

    if (method === "GET" && path === "/api/v1/settings") return jsonResponse(state);
    const credential = CREDENTIAL_PATH.exec(path);
    if (credential) {
      const kind = credential[1] as CredentialKind;
      const field = credentialField(kind);
      if (method === "PUT") {
        state = { ...state, [field]: { kind, configured: true, status: "ok", updated_at: NOW } };
        return jsonResponse(state[field]);
      }
      if (method === "DELETE") {
        state = { ...state, [field]: { kind, configured: false, status: null, updated_at: null } };
        return new Response(null, { status: 204 });
      }
    }
    if (method === "PUT" && path === "/api/v1/settings/ai-provider") {
      const parsed = JSON.parse(body) as { provider: never; model: string; base_url: string | null; api_key: string | null };
      // Mirrors the backend (BE-WR-03): a new destination without a new key drops the stored key.
      const previous = state.ai_provider;
      const destinationChanged =
        previous === null || previous.provider !== parsed.provider || previous.base_url !== parsed.base_url;
      state = {
        ...state,
        ai_provider: { provider: parsed.provider, model: parsed.model, base_url: parsed.base_url, updated_at: NOW },
        ...(parsed.api_key
          ? { ai_api_key: { kind: "ai_api_key" as const, configured: true, status: "ok" as const, updated_at: NOW } }
          : destinationChanged
            ? { ai_api_key: { kind: "ai_api_key" as const, configured: false, status: null, updated_at: null } }
            : {}),
      };
      return jsonResponse(state);
    }
    if (method === "PUT" && path === "/api/v1/settings/scanning") {
      state = { ...state, scanning: { ...JSON.parse(body), customized: true, updated_at: NOW } };
      return jsonResponse(state.scanning);
    }
    throw new Error(`unexpected ${method} ${path}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return {
    calls,
    writes: () => calls.filter((c) => c.method !== "GET"),
    state: () => state,
  };
}
