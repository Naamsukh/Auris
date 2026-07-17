import Link from "next/link";
import { ArrowRight } from "lucide-react";

import { backendFetch } from "@/lib/backend";
import type { Call } from "@/lib/types";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";

async function getCalls(): Promise<Call[]> {
  const res = await backendFetch("/calls");
  if (!res.ok) return [];
  return res.json();
}

function formatTs(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default async function CallsPage(props: PageProps<"/calls">) {
  const searchParams = await props.searchParams;
  const provider = typeof searchParams.provider === "string" ? searchParams.provider : "all";
  const direction = typeof searchParams.direction === "string" ? searchParams.direction : "all";
  const q = typeof searchParams.q === "string" ? searchParams.q.trim().toLowerCase() : "";

  const allCalls = await getCalls();
  const calls = allCalls.filter((c) => {
    if (provider !== "all" && c.provider !== provider) return false;
    if (direction !== "all" && c.direction !== direction) return false;
    if (
      q &&
      !(
        c.phone_number?.toLowerCase().includes(q) ||
        c.call_sid.toLowerCase().includes(q) ||
        c.call_id?.toLowerCase().includes(q)
      )
    )
      return false;
    return true;
  });

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Calls</h1>
        <p className="text-sm text-muted-foreground">
          Every inbound and outbound call, with the captured context and transcript.
        </p>
      </div>

      <form className="flex flex-wrap items-end gap-3" action="/calls">
        <div className="flex flex-col gap-1.5">
          <span className="text-xs text-muted-foreground">Search</span>
          <Input name="q" defaultValue={q} placeholder="Phone, call SID, or call ID" className="w-64" />
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs text-muted-foreground">Provider</span>
          <Select name="provider" defaultValue={provider}>
            <SelectTrigger className="w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All providers</SelectItem>
              <SelectItem value="telnyx">Telnyx</SelectItem>
              <SelectItem value="twilio">Twilio</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-xs text-muted-foreground">Direction</span>
          <Select name="direction" defaultValue={direction}>
            <SelectTrigger className="w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All directions</SelectItem>
              <SelectItem value="inbound">Inbound</SelectItem>
              <SelectItem value="outbound">Outbound</SelectItem>
            </SelectContent>
          </Select>
        </div>
        <Button type="submit" variant="outline">
          Apply filters
        </Button>
      </form>

      <Card>
        <CardContent className="px-0">
          {calls.length === 0 ? (
            <div className="py-10 text-center text-sm text-muted-foreground">No calls found.</div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Started</TableHead>
                  <TableHead>Direction</TableHead>
                  <TableHead>Provider</TableHead>
                  <TableHead>Phone</TableHead>
                  <TableHead>Call SID</TableHead>
                  <TableHead>Call ID</TableHead>
                  <TableHead>Bookings</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {calls.map((call) => (
                  <TableRow key={call.id}>
                    <TableCell className="whitespace-nowrap">{formatTs(call.started_at)}</TableCell>
                    <TableCell>
                      <Badge variant="outline" className="capitalize">
                        {call.direction}
                      </Badge>
                    </TableCell>
                    <TableCell className="capitalize">{call.provider}</TableCell>
                    <TableCell>{call.phone_number ?? "—"}</TableCell>
                    <TableCell className="font-mono text-xs">{call.call_sid}</TableCell>
                    <TableCell className="font-mono text-xs">{call.call_id ?? "—"}</TableCell>
                    <TableCell>{call.booking_count}</TableCell>
                    <TableCell>
                      <Button size="icon-sm" variant="ghost" render={<Link href={`/calls/${call.id}`} />}>
                        <ArrowRight />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
