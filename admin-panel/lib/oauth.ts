import "server-only";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const INTERNAL_API_KEY = process.env.INTERNAL_API_KEY ?? "";

export type ApaleoLoginFlow = {
  authorize_url: string;
  state: string;
  nonce: string;
  code_verifier: string;
};

export type PropertySummary = {
  id: string;
  apaleo_property_id: string;
  name: string;
  timezone: string;
  phone_number: string | null;
  personality_key: string;
  has_phone_number: boolean;
};

export type ExchangeResult = {
  session_token: string;
  tenant: { id: string; account_code: string; name: string | null };
  properties: PropertySummary[];
};

/**
 * The redirect URI Apaleo sends the browser back to.
 *
 * Must match a URI registered on the Apaleo Connect client exactly, so it is
 * derived from PANEL_BASE_URL when configured rather than from the incoming
 * request — a request-derived origin would vary behind proxies.
 */
export function oauthCallbackUrl(request: Request): string {
  const base = process.env.PANEL_BASE_URL ?? new URL(request.url).origin;
  return new URL("/api/oauth/callback", base).toString();
}

function internalHeaders(): Headers {
  if (!INTERNAL_API_KEY) {
    throw new Error("INTERNAL_API_KEY is not configured on the admin panel");
  }
  const headers = new Headers({ "X-Internal-Key": INTERNAL_API_KEY });
  return headers;
}

/**
 * Ask the backend for an authorize URL. The Apaleo client id and secret stay on
 * the backend; the panel only ever handles opaque values.
 */
export async function startApaleoLogin(redirectUri: string): Promise<ApaleoLoginFlow> {
  const url = `${BACKEND_URL}/auth/apaleo/start?redirect_uri=${encodeURIComponent(redirectUri)}`;
  const response = await fetch(url, { headers: internalHeaders(), cache: "no-store" });

  if (!response.ok) {
    throw new Error(
      response.status === 503
        ? "Apaleo sign-in is not configured on this deployment"
        : "Could not start Apaleo sign-in",
    );
  }
  return (await response.json()) as ApaleoLoginFlow;
}

export async function exchangeApaleoCode(payload: {
  code: string;
  code_verifier: string;
  redirect_uri: string;
  nonce: string;
}): Promise<ExchangeResult> {
  const headers = internalHeaders();
  headers.set("Content-Type", "application/json");

  const response = await fetch(`${BACKEND_URL}/auth/apaleo/exchange`, {
    method: "POST",
    headers,
    body: JSON.stringify(payload),
    cache: "no-store",
  });

  if (!response.ok) {
    // The backend's message is written for a hotelier to read (missing scope,
    // unverifiable account), so surface it rather than a generic failure.
    let detail = "Apaleo sign-in failed";
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      /* keep the default */
    }
    throw new Error(detail);
  }

  return (await response.json()) as ExchangeResult;
}
