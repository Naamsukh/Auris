import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { backendFetch } from "@/lib/backend";

// Thin proxy from Client Components to the FastAPI backend: forwards method,
// query string, and body, attaching X-Admin-Key server-side via backendFetch
// (see lib/backend.ts). The backend enforces auth itself (require_admin_key)
// on every request — this route does no authorization of its own.
async function proxy(request: NextRequest, path: string[]) {
  const pathname = "/" + path.join("/");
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

  const text = await res.text();
  return new NextResponse(text, {
    status: res.status,
    headers: { "Content-Type": res.headers.get("Content-Type") ?? "application/json" },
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
