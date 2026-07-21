import "server-only";
import { cookies } from "next/headers";
import { ADMIN_COOKIE_NAME } from "@/lib/constants";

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
 * The single chokepoint every Server Component / Route Handler uses to reach
 * the FastAPI backend. Reads the admin key from the httpOnly cookie set at
 * login and attaches it as X-Admin-Key — mirrors admin_client() in the old
 * streamlit_app/_shared.py.
 */
export async function backendFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const cookieStore = await cookies();
  const key = cookieStore.get(ADMIN_COOKIE_NAME)?.value;

  const headers = new Headers(init.headers);
  if (key) headers.set("X-Admin-Key", key);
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
