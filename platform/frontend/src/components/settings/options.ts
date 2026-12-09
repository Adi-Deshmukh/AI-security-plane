import type { ProviderName, ScannerCategory, SeverityName } from "@/lib/api/settings";

export const PROVIDERS: ReadonlyArray<{ value: ProviderName; label: string; placeholder: string }> = [
  { value: "openai", label: "OpenAI", placeholder: "gpt-4.1-mini" },
  { value: "anthropic", label: "Anthropic", placeholder: "claude-sonnet-4-5" },
  { value: "gemini", label: "Google Gemini", placeholder: "gemini-3.5-flash-lite" },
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

export const CATEGORIES: ReadonlyArray<{
  value: ScannerCategory;
  label: string;
  helper?: string;
}> = [
  {
    value: "sast",
    label: "Code analysis (AI + pattern rules)",
    helper: "Controls AI analysis and regex code-pattern rules",
  },
  { value: "secrets", label: "Secrets" },
  { value: "dependencies", label: "Dependencies", helper: "No dependency rules yet" },
];

export const MAX_EXCLUDED_GLOBS = 50;
export const MAX_FILE_SIZE_KB_MIN = 1;
export const MAX_FILE_SIZE_KB_MAX = 10240;
