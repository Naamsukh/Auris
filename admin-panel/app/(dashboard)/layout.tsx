import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { AppSidebar } from "@/components/app-sidebar";
import { RefreshButton } from "@/components/refresh-button";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { Separator } from "@/components/ui/separator";
import { backendFetch } from "@/lib/backend";
import { ACTIVE_PROPERTY_COOKIE_NAME } from "@/lib/constants";
import type { Me } from "@/lib/types";

/**
 * Loads the signed-in workspace once for the whole dashboard.
 *
 * Doing it in the layout means the sidebar knows the tenant's hotels on every
 * page, and an expired or revoked session is caught here rather than as a failed
 * fetch inside each page.
 */
export default async function DashboardLayout({ children }: { children: React.ReactNode }) {
  const response = await backendFetch("/auth/me");
  if (response.status === 401) {
    redirect("/login?error=Your+session+has+expired");
  }
  if (!response.ok) {
    throw new Error(`Could not load your workspace (HTTP ${response.status})`);
  }

  const me = (await response.json()) as Me;
  const cookieStore = await cookies();
  const activePropertyId = cookieStore.get(ACTIVE_PROPERTY_COOKIE_NAME)?.value ?? null;

  return (
    <SidebarProvider>
      <AppSidebar
        tenantName={me.tenant.name}
        properties={me.properties}
        activePropertyId={activePropertyId}
      />
      <SidebarInset>
        <header className="flex h-14 shrink-0 items-center justify-between gap-2 border-b px-4">
          <div className="flex items-center gap-2">
            <SidebarTrigger />
            <Separator orientation="vertical" className="h-4" />
          </div>
          <RefreshButton />
        </header>
        <div className="mx-auto flex w-full max-w-7xl flex-1 flex-col gap-6 p-6">{children}</div>
      </SidebarInset>
    </SidebarProvider>
  );
}
