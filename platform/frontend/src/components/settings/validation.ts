// Client-side checks mirror the backend rules for fast feedback only; the backend is authoritative.
import { MAX_EXCLUDED_GLOBS, MAX_FILE_SIZE_KB_MAX, MAX_FILE_SIZE_KB_MIN } from "./options";

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

export function validateModel(model: string): string | null {
  return model.trim() === "" ? "Enter a model name." : null;
}

export function validateBaseUrl(raw: string): string | null {
  const message = "Use an https URL, or http on localhost or 127.0.0.1.";
  const value = raw.trim();
  if (value === "" || /\s/.test(value)) return message;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    return message;
  }
  // BE-WR-04: a key-in-URL would be stored and shown in plaintext; the backend rejects it too.
  if (value.includes("?")) return "Remove the query string. Put API keys in the API key field.";
  if (url.username || url.password || url.hash || !url.hostname) return message;
  if (url.protocol === "https:") return null;
  if (url.protocol === "http:" && LOCAL_HOSTS.has(url.hostname)) return null;
  return message;
}

/** Non-empty trimmed lines, in order. */
export function parseGlobs(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

export function validateGlobs(globs: string[]): string | null {
  const extra = globs.length - MAX_EXCLUDED_GLOBS;
  return extra > 0 ? `Up to ${MAX_EXCLUDED_GLOBS} paths. Remove ${extra} to save.` : null;
}

export function parseMaxFileSize(raw: string): number | null {
  if (!/^\d+$/.test(raw.trim())) return null;
  const value = Number(raw.trim());
  return value >= MAX_FILE_SIZE_KB_MIN && value <= MAX_FILE_SIZE_KB_MAX ? value : null;
}

export const MAX_FILE_SIZE_MESSAGE = "Enter a whole number from 1 to 10240.";
export const CATEGORIES_MESSAGE = "Select at least one scanner category.";
