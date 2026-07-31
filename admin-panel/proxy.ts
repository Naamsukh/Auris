import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { SESSION_COOKIE_NAME } from "@/lib/constants";

// Optimistic auth check only (cookie presence, not validity) — the backend
// verifies the session's signature, the tenant's status, and the revocation
// watermark on every request via require_session.
// See: node_modules/next/dist/docs/.../guides/authentication.md#optimistic-checks-with-proxy-optional
export function proxy(request: NextRequest) {
  const isAuthed = request.cookies.has(SESSION_COOKIE_NAME);
  const { pathname } = request.nextUrl;

  if (!isAuthed && pathname !== "/login") {
    return NextResponse.redirect(new URL("/login", request.url));
  }

  if (isAuthed && pathname === "/login") {
    return NextResponse.redirect(new URL("/", request.url));
  }

  return NextResponse.next();
}

export const config = {
  // Runs on page routes only. /api/* is either the backend proxy (which
  // authenticates server-side) or the OAuth routes, which must stay reachable
  // while signed out — and a redirect response makes no sense to a fetch() caller.
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico).*)"],
};
