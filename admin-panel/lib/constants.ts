// Shared between proxy.ts (edge-safe, no server-only APIs) and lib/backend.ts
// (Server Components / Route Handlers), so it must stay free of Node-only imports.

/** Our own session token, issued by the backend after Apaleo signs the user in. */
export const SESSION_COOKIE_NAME = "auris_session";

/** In-flight OAuth attempt: state, nonce, and the PKCE verifier. Short-lived. */
export const OAUTH_COOKIE_NAME = "auris_oauth";

/**
 * Which hotel the user is looking at. Readable by the browser on purpose — the
 * property switcher sets it — and it grants nothing on its own: the backend
 * checks that the id belongs to the session's tenant on every request.
 */
export const ACTIVE_PROPERTY_COOKIE_NAME = "auris_active_property";

/** Matches the backend's session lifetime (services/session_tokens.SESSION_TTL). */
export const SESSION_MAX_AGE_SECONDS = 60 * 60 * 24;

/** An OAuth round trip is a redirect and a form post, not a browsing session. */
export const OAUTH_MAX_AGE_SECONDS = 60 * 5;

/**
 * Backend paths the browser may reach through the catch-all proxy.
 *
 * An allowlist rather than a blocklist: the proxy attaches server-side
 * credentials, so anything reachable through it is reachable *as* the signed-in
 * tenant. Operator tooling, the OAuth exchange, and the telephony webhooks are
 * absent deliberately — none of them is the browser's business.
 */
export const PROXYABLE_PREFIXES = [
  "/faqs",
  "/chat",
  "/calls",
  "/bookings",
  "/stats",
  "/personalities",
  "/outbound",
  "/auth/me",
  "/health",
] as const;
