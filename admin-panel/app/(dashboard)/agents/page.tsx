import { Bot } from "lucide-react";
import { backendFetch } from "@/lib/backend";
import type { Personality } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";

async function getPersonalities(): Promise<Personality[]> {
  const res = await backendFetch("/admin/personalities");
  if (!res.ok) return [];
  return res.json();
}

export default async function AgentsPage() {
  const personalities = await getPersonalities();

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Agents"
        description="Voice personalities available for calls. Read-only for now — prompt and voice editing is a code change in backend/app/personalities.py."
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {personalities.map((p) => (
          <Card key={p.key}>
            <CardContent className="flex flex-col gap-3">
              <div className="flex size-9 items-center justify-center rounded-lg border bg-background/50">
                <Bot className="size-4 text-muted-foreground" strokeWidth={1.75} />
              </div>
              <div className="font-medium">{p.name}</div>
              <div className="flex flex-wrap gap-1.5">
                <Badge variant="outline" className="capitalize">
                  {p.provider}
                </Badge>
              </div>
              <div className="truncate font-mono text-xs text-muted-foreground">{p.voice_id}</div>
            </CardContent>
          </Card>
        ))}
      </div>
    </div>
  );
}
