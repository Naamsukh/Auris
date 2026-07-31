import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { OAUTH_COOKIE_NAME, OAUTH_MAX_AGE_SECONDS } from "@/lib/constants";
import { isHttps } from "@/lib/cookie-scheme";
import { oauthCallbackUrl, startApaleoLogin } from "@/lib/oauth";

/**
 * Begin "Sign in with Apaleo" — which is also how the app gets installed.
 *
 * These routes live under /api/oauth rather than /api/auth so they don't collide
 * with the catch-all proxy that forwards the backend's own /auth/* paths.
 */
export async function GET(request: NextRequest) {
  const redirectUri = oauthCallbackUrl(request);

  let flow;
  try {
    flow = await startApaleoLogin(redirectUri);
  } catch (error) {
    const reason = error instanceof Error ? error.message : "unknown";
    return NextResponse.redirect(
      new URL(`/login?error=${encodeURIComponent(reason)}`, request.url),
    );
  }

  const response = NextResponse.redirect(flow.authorize_url);
  // state, nonce, and the PKCE verifier are what the callback proves it knows.
  // httpOnly so page scripts can't read them, and short-lived because an
  // authorization round trip takes seconds, not days.
  response.cookies.set(
    OAUTH_COOKIE_NAME,
    JSON.stringify({
      state: flow.state,
      nonce: flow.nonce,
      code_verifier: flow.code_verifier,
      redirect_uri: redirectUri,
    }),
    {
      httpOnly: true,
      secure: isHttps(request),
      sameSite: "lax",
      path: "/",
      maxAge: OAUTH_MAX_AGE_SECONDS,
    },
  );
  return response;
}
