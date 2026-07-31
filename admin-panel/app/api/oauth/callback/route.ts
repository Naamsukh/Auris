import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import {
  ACTIVE_PROPERTY_COOKIE_NAME,
  OAUTH_COOKIE_NAME,
  SESSION_COOKIE_NAME,
  SESSION_MAX_AGE_SECONDS,
} from "@/lib/constants";
import { isHttps } from "@/lib/cookie-scheme";
import { exchangeApaleoCode } from "@/lib/oauth";

type PendingFlow = {
  state: string;
  nonce: string;
  code_verifier: string;
  redirect_uri: string;
};

/** Length-safe constant-time comparison, so a wrong state leaks no prefix. */
function sameSecret(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function failed(request: NextRequest, reason: string): NextResponse {
  const response = NextResponse.redirect(
    new URL(`/login?error=${encodeURIComponent(reason)}`, request.url),
  );
  // A failed attempt is spent: clear it so a stale verifier can't be reused.
  response.cookies.delete(OAUTH_COOKIE_NAME);
  return response;
}

/**
 * Where Apaleo returns after the hotelier consents.
 *
 * The pending-flow cookie is what ties this callback to the browser that started
 * it. Without that check, an attacker could complete a flow for *their* Apaleo
 * account in a victim's browser and have the victim work inside the attacker's
 * workspace — so a missing or mismatched state ends the attempt.
 */
export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;

  const apaleoError = params.get("error");
  if (apaleoError) {
    // The hotelier declined consent, or Apaleo refused the request.
    return failed(request, params.get("error_description") ?? apaleoError);
  }

  const code = params.get("code");
  const state = params.get("state");
  if (!code || !state) {
    return failed(request, "Apaleo did not return an authorization code");
  }

  const pendingRaw = request.cookies.get(OAUTH_COOKIE_NAME)?.value;
  if (!pendingRaw) {
    return failed(request, "This sign-in link has expired — please try again");
  }

  let pending: PendingFlow;
  try {
    pending = JSON.parse(pendingRaw) as PendingFlow;
  } catch {
    return failed(request, "This sign-in attempt is unreadable — please try again");
  }

  if (!pending.state || !sameSecret(pending.state, state)) {
    return failed(request, "This sign-in attempt could not be verified");
  }

  let result;
  try {
    result = await exchangeApaleoCode({
      code,
      code_verifier: pending.code_verifier,
      redirect_uri: pending.redirect_uri,
      nonce: pending.nonce,
    });
  } catch (error) {
    return failed(request, error instanceof Error ? error.message : "Apaleo sign-in failed");
  }

  const response = NextResponse.redirect(new URL("/", request.url));
  const secure = isHttps(request);

  response.cookies.set(SESSION_COOKIE_NAME, result.session_token, {
    httpOnly: true,
    secure,
    sameSite: "lax",
    path: "/",
    maxAge: SESSION_MAX_AGE_SECONDS,
  });
  response.cookies.delete(OAUTH_COOKIE_NAME);

  // Signing in as a different Apaleo account must not leave the previous
  // account's property selected. Pick this account's first hotel, or clear it.
  const firstProperty = result.properties[0];
  if (firstProperty) {
    response.cookies.set(ACTIVE_PROPERTY_COOKIE_NAME, firstProperty.id, {
      httpOnly: false,
      secure,
      sameSite: "lax",
      path: "/",
      maxAge: SESSION_MAX_AGE_SECONDS,
    });
  } else {
    response.cookies.delete(ACTIVE_PROPERTY_COOKIE_NAME);
  }

  return response;
}
