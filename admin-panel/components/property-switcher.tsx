"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState, useTransition } from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { ACTIVE_PROPERTY_COOKIE_NAME, SESSION_MAX_AGE_SECONDS } from "@/lib/constants";
import type { PropertySummary } from "@/lib/types";

function writePropertyCookie(propertyId: string): void {
  document.cookie = `${ACTIVE_PROPERTY_COOKIE_NAME}=${propertyId}; path=/; max-age=${SESSION_MAX_AGE_SECONDS}; samesite=lax`;
}

/**
 * Picks which hotel the panel is showing.
 *
 * The selection lives in a cookie the server reads on the next request, which is
 * why changing it calls `router.refresh()` — the pages are Server Components, so
 * the data comes back scoped from the backend rather than being filtered here.
 *
 * The cookie is readable by the browser and grants nothing on its own: the
 * backend confirms the property belongs to the session's tenant on every request,
 * so editing it by hand just produces a 404.
 */
export function PropertySwitcher({
  properties,
  activePropertyId,
}: {
  properties: PropertySummary[];
  activePropertyId: string | null;
}) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [selected, setSelected] = useState(activePropertyId ?? properties[0]?.id ?? "");

  // Sign-in sets this cookie, but it can go missing while the session lives on —
  // cleared by the browser, or a first hotel synced after the session started.
  // Writing it here (once, then one refresh) keeps every page's request scoped
  // instead of failing for a missing property header.
  const needsCookie = !activePropertyId && properties.length > 0;
  useEffect(() => {
    if (!needsCookie) return;
    writePropertyCookie(properties[0].id);
    router.refresh();
  }, [needsCookie, properties, router]);

  if (properties.length === 0) {
    return (
      <p className="px-1 text-[11px] text-muted-foreground">
        No hotels synced from Apaleo yet.
      </p>
    );
  }

  // One hotel is the common case; a dropdown of one is just noise.
  if (properties.length === 1) {
    return (
      <p className="truncate px-1 text-[11px] text-muted-foreground" title={properties[0].name}>
        {properties[0].name}
      </p>
    );
  }

  function handleChange(value: string) {
    setSelected(value);
    writePropertyCookie(value);
    startTransition(() => router.refresh());
  }

  return (
    <Select
      value={selected}
      onValueChange={(value) => handleChange(String(value))}
      disabled={pending}
    >
      <SelectTrigger size="sm" className="w-full">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {properties.map((property) => (
          <SelectItem key={property.id} value={property.id}>
            {property.name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
