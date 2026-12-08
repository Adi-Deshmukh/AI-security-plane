/** Open-redirect guard: returns `raw` only when it is a same-origin relative path, else "/". */
export function safeNextPath(raw: string | null): string {
  if (!raw) return "/";
  if (!raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  for (const ch of raw) {
    const code = ch.charCodeAt(0);
    if (ch === "\\" || code <= 0x1f || code === 0x7f) return "/";
  }
  try {
    if (new URL(raw, "http://x").origin !== "http://x") return "/";
  } catch {
    return "/";
  }
  return raw;
}
