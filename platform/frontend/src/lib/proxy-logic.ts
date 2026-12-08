const STATIC_FILE = /\.[a-z0-9]+$/i;

/** Query marker the API client adds when the backend answered 401 for the current session. */
export const EXPIRED_REASON_QUERY = "reason=expired";

function sessionRejected(search: string): boolean {
  return new URLSearchParams(search).get("reason") === "expired";
}

/**
 * Presence-only routing decision. Returns the path to redirect to, or null to continue.
 * This is NOT authorization: the backend validates the session on every API call (D-28).
 */
export function decideRedirect(
  pathname: string,
  hasSessionCookie: boolean,
  search = "",
): string | null {
  if (pathname.startsWith("/api/") || pathname.startsWith("/_next/") || STATIC_FILE.test(pathname)) {
    return null;
  }
  if (pathname === "/login") {
    // The backend already rejected this session: the cookie (if still present) is dead, so the
    // form must stay reachable instead of bouncing to / and back (FE-CR-01).
    if (sessionRejected(search)) return null;
    return hasSessionCookie ? "/" : null;
  }
  return hasSessionCookie ? null : "/login";
}
