import type { SettingsOverview } from "@/lib/api/settings";

/** Builds a SettingsOverview payload for tests; defaults are a fresh install. */
export function overview(overrides: Partial<SettingsOverview> = {}): SettingsOverview {
  return {
    github: { kind: "github_pat", configured: false, status: null, updated_at: null },
    ai_api_key: { kind: "ai_api_key", configured: false, status: null, updated_at: null },
    ai_provider: null,
    scanning: {
      min_severity: "low",
      enabled_categories: ["sast", "secrets", "dependencies"],
      excluded_globs: [],
      max_file_size_kb: 1024,
      customized: false,
      updated_at: null,
    },
    ...overrides,
  };
}

export const CONFIGURED_OK = {
  configured: true,
  status: "ok" as const,
  updated_at: "2026-12-08T10:00:00Z",
};
