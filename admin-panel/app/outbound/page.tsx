import { backendFetch } from "@/lib/backend";
import type { Personality } from "@/lib/types";
import { OutboundForm } from "@/components/outbound/outbound-form";

async function getPersonalities(): Promise<Personality[]> {
  const res = await backendFetch("/admin/personalities");
  if (!res.ok) return [];
  return res.json();
}

export default async function OutboundPage() {
  const personalities = await getPersonalities();

  return (
    <div className="flex max-w-lg flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Outbound Call</h1>
        <p className="text-sm text-muted-foreground">
          Dial a phone number — the selected provider connects the answered call to the same
          pipeline used for inbound calls.
        </p>
      </div>
      <OutboundForm personalities={personalities} />
    </div>
  );
}
