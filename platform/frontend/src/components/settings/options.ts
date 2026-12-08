import type { ProviderName, ScannerCategory, SeverityName } from "@/lib/api/settings";

export const PROVIDERS: ReadonlyArray<{ value: ProviderName; label: string; placeholder: string }> = [
  { value: "openai", label: "OpenAI", placeholder: "gpt-…" },
  { value: "anthropic", label: "Anthropic", placeholder: "claude-…" },
  { value: "gemini", label: "Google Gemini", placeholder: "gemini-…" },
  { value: "openai_compatible", label: "OpenAI-compatible (Ollama, others)", placeholder: "llama3.1" },
];

/** Short provider names for compact metadata (dashboard). */
export const PROVIDER_SHORT: Record<ProviderName, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  gemini: "Google Gemini",
  openai_compatible: "OpenAI-compatible",
};

export const SEVERITIES: ReadonlyArray<{ value: SeverityName; label: string; dot: string }> = [
  { value: "info", label: "Info", dot: "bg-severity-info" },
  { value: "low", label: "Low", dot: "bg-severity-low" },
  { value: "medium", label: "Medium", dot: "bg-severity-medium" },
  { value: "high", label: "High", dot: "bg-severity-high" },
  { value: "critical", label: "Critical", dot: "bg-severity-critical" },
];

export const CATEGORIES: ReadonlyArray<{ value: ScannerCategory; label: string }> = [
  { value: "sast", label: "SAST" },
  { value: "secrets", label: "Secrets" },
  { value: "dependencies", label: "Dependencies" },
];

export const MAX_EXCLUDED_GLOBS = 50;
export const MAX_FILE_SIZE_KB_MIN = 1;
export const MAX_FILE_SIZE_KB_MAX = 10240;
