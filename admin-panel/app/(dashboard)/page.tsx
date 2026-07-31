import {
  Activity,
  Bot,
  Calendar,
  HelpCircle,
  MessageSquare,
  Network,
  Phone,
  PhoneOutgoing,
} from "lucide-react";

import { backendFetch } from "@/lib/backend";
import type { AdminStats, Health, Me } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { StatCard } from "@/components/dashboard/stat-card";
import { QuickActionCard } from "@/components/dashboard/quick-action-card";
import { FeaturePanel } from "@/components/dashboard/feature-panel";

async function getStats(): Promise<AdminStats | null> {
  const res = await backendFetch("/stats");
  if (!res.ok) return null;
  return res.json();
}

async function getHealth(): Promise<Health | null> {
  const res = await backendFetch("/health");
  if (!res.ok) return null;
  return res.json();
}

async function getMe(): Promise<Me | null> {
  const res = await backendFetch("/auth/me");
  if (!res.ok) return null;
  return res.json();
}

export default async function DashboardPage() {
  const [stats, health, me] = await Promise.all([getStats(), getHealth(), getMe()]);
  const orchestratorOnline = stats?.orchestrator_online && health?.status === "ok";
  // Numbers are provisioned for a hotel rather than self-served, so a freshly
  // installed workspace has an agent that nobody can reach yet. Say so plainly
  // instead of showing an apparently working dashboard.
  const awaitingNumber = me !== null && me.properties.every((p) => !p.has_phone_number);

  return (
    <div className="flex flex-col gap-8">
      <PageHeader title="Dashboard" description={me?.tenant.name ?? "Auris Control Panel"} />

      {awaitingNumber && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-3 text-sm">
          <p className="font-medium">Your phone number isn&apos;t active yet</p>
          <p className="mt-1 text-muted-foreground">
            {me.properties.length === 0
              ? "No hotels have synced from Apaleo yet. Reconnect your Apaleo account if this persists."
              : "Get in touch and we'll assign a number to your hotel — until then the agent can't take calls, but you can add FAQs and try it in Chat."}
          </p>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard icon={Phone} value={stats?.total_calls ?? "—"} label="Total Calls" />
        <StatCard icon={Calendar} value={stats?.total_bookings ?? "—"} label="Bookings" />
        <StatCard icon={HelpCircle} value={stats?.total_faqs ?? "—"} label="FAQs" />
        <StatCard
          icon={Network}
          value={orchestratorOnline ? "Online" : "Offline"}
          valueClassName={orchestratorOnline ? "text-emerald-500" : "text-destructive"}
          label="Orchestrator"
          sublabel={health ? `db ${health.db_ok ? "ok" : "down"}` : undefined}
          sublabelIcon={Activity}
        />
      </div>

      <div className="flex flex-col gap-3">
        <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Quick Actions
        </div>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <QuickActionCard
            icon={PhoneOutgoing}
            title="Place Outbound Call"
            description="Dial a number to test the voice agent"
            href="/outbound"
          />
          <QuickActionCard
            icon={Phone}
            title="View Calls"
            description="Browse call history and transcripts"
            href="/calls"
          />
          <QuickActionCard
            icon={HelpCircle}
            title="Manage FAQs"
            description="Edit the knowledge base"
            href="/faqs"
          />
          <QuickActionCard
            icon={MessageSquare}
            title="Chat with Agent"
            description="Text-only test console"
            href="/chat"
          />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <FeaturePanel
          icon={Phone}
          title="Calls"
          description="Every inbound and outbound call, with transcripts and captured context."
          features={[
            { icon: Phone, label: "Provider call SID + log-correlation call ID" },
            { icon: MessageSquare, label: "Turn-by-turn transcript viewer" },
            { icon: HelpCircle, label: "Full transcript copy/download" },
          ]}
          ctaLabel="Open Calls"
          href="/calls"
        />
        <FeaturePanel
          icon={HelpCircle}
          title="FAQs"
          description="Question/answer pairs embedded into pgvector for retrieval during calls."
          features={[
            { icon: HelpCircle, label: "Create, edit, and delete FAQs" },
            { icon: Network, label: "OpenAI embeddings for retrieval" },
            { icon: Phone, label: "Used live by the voice and chat agent" },
          ]}
          ctaLabel="Open FAQs"
          href="/faqs"
        />
        <FeaturePanel
          icon={Bot}
          title="Agents"
          description="Voice personalities available for calls."
          features={[
            { icon: Bot, label: "Name, TTS provider, and voice ID" },
            { icon: PhoneOutgoing, label: "Selectable per outbound test call" },
            { icon: HelpCircle, label: "Read-only for now" },
          ]}
          ctaLabel="Open Agents"
          href="/agents"
        />
      </div>
    </div>
  );
}
