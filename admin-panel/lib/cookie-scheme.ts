/**
 * Whether the browser reached us over TLS.
 *
 * A `Secure` cookie is silently dropped on a plain HTTP connection, so guessing
 * from NODE_ENV breaks sign-in when the app is deployed without TLS in front:
 * the login would succeed and then bounce straight back to /login, because the
 * cookie was never stored. Trust the reverse proxy's X-Forwarded-Proto first,
 * then fall back to the request's own scheme.
 */
export function isHttps(request: Request): boolean {
  const forwardedProto = request.headers.get("x-forwarded-proto");
  if (forwardedProto) {
    return forwardedProto.split(",")[0].trim() === "https";
  }
  return new URL(request.url).protocol === "https:";
}
