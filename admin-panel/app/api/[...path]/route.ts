import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { backendFetch } from "@/lib/backend";
import { PROXYABLE_PREFIXES } from "@/lib/constants";

/**
 * Resolve a proxied path, or null if the browser has no business reaching it.
 *
 * This proxy attaches the session credential server-side, so whatever it
 * forwards is reached *as* the signed-in tenant. Two things follow: traversal
 * segments must be refused rather than normalized (they could walk out of the
 * intended path space), and only an allowlist of prefixes may be forwarded, so
 * operator tooling and the OAuth exchange stay unreachable from a page script.
 */
function resolvePath(segments: string[]): string | null {
  if (segments.length === 0) return null;

  for (const segment of segments) {
    if (
      segment === "" ||
      segment === "." ||
      segment === ".." ||
      segment.includes("/") ||
      segment.includes("\\") ||
      // Decoded traversal (%2e%2e) and scheme-ish segments would both escape
      // the path space; the backend has no path needing either.
      segment.includes("%") ||
      segment.includes(":")
    ) {
      return null;
    }
  }

  const pathname = "/" + segments.join("/");
  const allowed = PROXYABLE_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
  return allowed ? pathname : null;
}

/**
 * Reject cross-site state changes.
 *
 * The session cookie is SameSite=Lax, which already blocks the common cases, but
 * an explicit same-origin check costs nothing and covers the edges Lax doesn't
 * (older browsers, sibling subdomains).
 */
function isCrossSiteWrite(request: NextRequest): boolean {
  if (["GET", "HEAD", "OPTIONS"].includes(request.method)) return false;

  const site = request.headers.get("sec-fetch-site");
  if (site) return site !== "same-origin";

  const origin = request.headers.get("origin");
  if (!origin) return false; // non-browser client; the backend still authenticates it
  return origin !== request.nextUrl.origin;
}

// Thin proxy from Client Components to the FastAPI backend: forwards method,
// query string, and body, attaching the session server-side via backendFetch
// (see lib/backend.ts). The backend authenticates every request itself; the
// checks here narrow what can be asked for in the first place.
async function proxy(request: NextRequest, path: string[]) {
  if (isCrossSiteWrite(request)) {
    return NextResponse.json({ error: "cross-site request refused" }, { status: 403 });
  }

  const pathname = resolvePath(path);
  if (pathname === null) {
    return NextResponse.json({ error: "not found" }, { status: 404 });
  }

  const search = request.nextUrl.search;
  const hasBody = !["GET", "HEAD"].includes(request.method);

  const res = await backendFetch(`${pathname}${search}`, {
    method: request.method,
    body: hasBody ? await request.text() : undefined,
  });

  // 204/205/304 must not carry a body — the fetch spec (and NextResponse)
  // rejects constructing a response with one, even an empty string.
  if (res.status === 204 || res.status === 205 || res.status === 304) {
    return new NextResponse(null, { status: res.status });
  }

  const contentType = res.headers.get("Content-Type") ?? "application/json";
  // SSE (chat streaming) must be piped through live — buffering into a
  // string via .text() would wait for the whole backend stream to finish
  // before the browser ever sees a byte, defeating the point of streaming.
  if (contentType.includes("text/event-stream")) {
    return new NextResponse(res.body, {
      status: res.status,
      headers: {
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        Connection: "keep-alive",
      },
    });
  }

  const text = await res.text();
  return new NextResponse(text, {
    status: res.status,
    headers: { "Content-Type": contentType },
  });
}

export async function GET(request: NextRequest, ctx: RouteContext<"/api/[...path]">) {
  const { path } = await ctx.params;
  return proxy(request, path);
}

export async function POST(request: NextRequest, ctx: RouteContext<"/api/[...path]">) {
  const { path } = await ctx.params;
  return proxy(request, path);
}

export async function PUT(request: NextRequest, ctx: RouteContext<"/api/[...path]">) {
  const { path } = await ctx.params;
  return proxy(request, path);
}

export async function DELETE(request: NextRequest, ctx: RouteContext<"/api/[...path]">) {
  const { path } = await ctx.params;
  return proxy(request, path);
}
