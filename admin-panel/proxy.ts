import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { ADMIN_COOKIE_NAME } from "@/lib/constants";

// Optimistic auth check only (cookie presence, not validity) — the backend
// itself rejects an invalid/expired key on every request via require_admin_key.
// See: node_modules/next/dist/docs/.../guides/authentication.md#optimistic-checks-with-proxy-optional
export function proxy(request: NextRequest) {
  const isAuthed = request.cookies.has(ADMIN_COOKIE_NAME);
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
  // Runs on page routes only. All /api/* routes proxy to the FastAPI backend,
  // which enforces auth itself (via X-Admin-Key / require_admin_key) — a
  // redirect response wouldn't make sense for a fetch() caller anyway.
  matcher: ["/((?!api|_next/static|_next/image|favicon.ico).*)"],
};
