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

  const response = NextResponse.json({ ok: true });
  response.cookies.set(ADMIN_COOKIE_NAME, key, {
    httpOnly: true,
    secure: process.env.NODE_ENV === "production",
    sameSite: "lax",
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });
  return response;
}
