// Shared between proxy.ts (edge-safe, no server-only APIs) and lib/backend.ts
// (Server Components / Route Handlers), so it must stay free of Node-only imports.
export const ADMIN_COOKIE_NAME = "admin_key";
