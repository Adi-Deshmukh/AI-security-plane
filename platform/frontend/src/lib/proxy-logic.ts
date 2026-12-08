const STATIC_FILE = /\.[a-z0-9]+$/i;

/**
 * Presence-only routing decision. Returns the path to redirect to, or null to continue.
 * This is NOT authorization: the backend validates the session on every API call (D-28).
 */
export function decideRedirect(pathname: string, hasSessionCookie: boolean): string | null {
  if (pathname.startsWith("/api/") || pathname.startsWith("/_next/") || STATIC_FILE.test(pathname)) {
    return null;
  }
  if (pathname === "/login") return hasSessionCookie ? "/" : null;
  return hasSessionCookie ? null : "/login";
}
