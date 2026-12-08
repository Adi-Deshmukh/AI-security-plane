/** Name of the HttpOnly session cookie set by the backend. The frontend never reads its value. */
export const SESSION_COOKIE_NAME = "aiscp_session";

// CSRF token lives in memory only (never localStorage/sessionStorage).
let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

export function getCsrfToken(): string | null {
  return csrfToken;
}
