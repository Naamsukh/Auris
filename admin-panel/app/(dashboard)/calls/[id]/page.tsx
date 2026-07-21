import Link from "next/link";
import { notFound } from "next/navigation";
import { ArrowLeft } from "lucide-react";

import { backendFetch } from "@/lib/backend";
import type { Call, CallTranscriptTurn } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { TranscriptViewer } from "@/components/calls/transcript-viewer";
import { CopyableBlock } from "@/components/calls/copyable-block";

async function getCall(id: string): Promise<Call | null> {
  const res = await backendFetch(`/calls/${id}`);
  if (!res.ok) return null;
  return res.json();
}

async function getTranscript(id: string): Promise<CallTranscriptTurn[]> {
  const res = await backendFetch(`/calls/${id}/transcript`);
  if (!res.ok) return [];
  return res.json();
}

function formatTs(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString();
}

export default async function CallDetailPage(props: PageProps<"/calls/[id]">) {
  const { id } = await props.params;
  const [call, turns] = await Promise.all([getCall(id), getTranscript(id)]);

  if (!call) notFound();

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center gap-3">
        <Button size="icon-sm" variant="ghost" render={<Link href="/calls" />}>
          <ArrowLeft />
        </Button>
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Call #{call.id}</h1>
          <p className="text-sm text-muted-foreground">
            {formatTs(call.started_at)}
            {call.ended_at && ` — ${formatTs(call.ended_at)}`}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Details</CardTitle>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-y-3 text-sm">
            <span className="text-muted-foreground">Direction</span>
            <Badge variant="outline" className="w-fit capitalize">
              {call.direction}
            </Badge>
            <span className="text-muted-foreground">Provider</span>
            <span className="capitalize">{call.provider}</span>
            <span className="text-muted-foreground">Phone number</span>
            <span>{call.phone_number ?? "—"}</span>
            <span className="text-muted-foreground">Bookings</span>
            <span>{call.booking_count}</span>
            <span className="text-muted-foreground">Call SID (provider)</span>
            <span className="font-mono text-xs">{call.call_sid}</span>
            <span className="text-muted-foreground">Call ID (log correlation)</span>
            <span className="font-mono text-xs">{call.call_id ?? "—"}</span>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Caller context</CardTitle>
          </CardHeader>
          <CardContent>
            <CopyableBlock text={call.caller_context ?? "No caller context captured."} />
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Full transcript</CardTitle>
        </CardHeader>
        <CardContent>
          <CopyableBlock text={call.full_transcript ?? "No transcript recorded."} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Turn-by-turn transcript</CardTitle>
        </CardHeader>
        <CardContent>
          <TranscriptViewer turns={turns} />
        </CardContent>
      </Card>
    </div>
  );
}
