import { NextResponse } from "next/server";
import { ADMIN_COOKIE_NAME } from "@/lib/constants";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";

export async function POST(request: Request) {
  const body = await request.json().catch(() => null);
  const key = body?.key;

  if (!key || typeof key !== "string") {
    return NextResponse.json({ error: "Admin key required" }, { status: 400 });
  }

  let verifyRes: Response;
  try {
    verifyRes = await fetch(`${BACKEND_URL}/admin/auth/verify`, {
      headers: { "X-Admin-Key": key },
      cache: "no-store",
    });
  } catch {
    return NextResponse.json(
      { error: `Could not reach backend at ${BACKEND_URL}` },
      { status: 502 },
    );
  }

  if (!verifyRes.ok) {
    return NextResponse.json({ error: "Invalid admin key" }, { status: 401 });
  }

  // A `Secure` cookie is silently dropped by the browser on a plain HTTP
  // connection — checking NODE_ENV instead of the actual request scheme
  // meant the cookie never got set at all when deployed without TLS in
  // front (e.g. hitting the EC2 box directly over http://), so login would
  // "succeed" (verify returns 200) but bounce straight back to /login on
  // the next request. Trust X-Forwarded-Proto first (reverse proxy/ALB
  // terminating TLS), falling back to the request's own scheme.
  const forwardedProto = request.headers.get("x-forwarded-proto");
  const isHttps = forwardedProto
    ? forwardedProto === "https"
    : new URL(request.url).protocol === "https:";

  const response = NextResponse.json({ ok: true });
  response.cookies.set(ADMIN_COOKIE_NAME, key, {
    httpOnly: true,
    secure: isHttps,
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });
  return response;
}
