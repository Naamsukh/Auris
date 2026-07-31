import "server-only";
import { cookies } from "next/headers";
import { ACTIVE_PROPERTY_COOKIE_NAME, SESSION_COOKIE_NAME } from "@/lib/constants";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";

export class BackendError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/**
 * The single chokepoint every Server Component / Route Handler uses to reach the
 * FastAPI backend.
 *
 * Attaches the session token from the httpOnly cookie as a bearer token, plus the
 * selected hotel as X-Property-Id. The browser never holds a credential, and
 * neither header is trusted on its own: the backend verifies the session's
 * signature and confirms the property belongs to that session's tenant.
 */
export async function backendFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const cookieStore = await cookies();
  const sessionToken = cookieStore.get(SESSION_COOKIE_NAME)?.value;
  const activeProperty = cookieStore.get(ACTIVE_PROPERTY_COOKIE_NAME)?.value;

  const headers = new Headers(init.headers);
  if (sessionToken) headers.set("Authorization", `Bearer ${sessionToken}`);
  if (activeProperty) headers.set("X-Property-Id", activeProperty);
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  return fetch(`${BACKEND_URL}${path}`, { ...init, headers, cache: "no-store" });
}

export async function backendJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await backendFetch(path, init);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new BackendError(res.status, text || res.statusText);
  }
  return (await res.json()) as T;
}
