import { NextResponse, type NextRequest } from "next/server";

import { SESSION_COOKIE_NAME } from "@/lib/auth";
import { decideRedirect } from "@/lib/proxy-logic";

// Optimistic redirect only: a cookie being present proves nothing about the session.
// The backend is the authority and answers 401 for anything invalid (D-28).
export function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  const target = decideRedirect(pathname, request.cookies.has(SESSION_COOKIE_NAME));
  if (target === null) return NextResponse.next();
  const url = request.nextUrl.clone();
  url.pathname = target;
  url.search = target === "/login" && pathname !== "/" ? `?next=${encodeURIComponent(pathname + search)}` : "";
  return NextResponse.redirect(url);
}

export const config = {
  matcher: ["/((?!api/|_next/|.*\..*).*)"],
};
