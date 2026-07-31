import { NextResponse } from "next/server";
import { ACTIVE_PROPERTY_COOKIE_NAME, SESSION_COOKIE_NAME } from "@/lib/constants";

export async function POST() {
  const response = NextResponse.json({ ok: true });
  response.cookies.delete(SESSION_COOKIE_NAME);
  // Clear the selected hotel too, so the next sign-in doesn't inherit it.
  response.cookies.delete(ACTIVE_PROPERTY_COOKIE_NAME);
  return response;
}
