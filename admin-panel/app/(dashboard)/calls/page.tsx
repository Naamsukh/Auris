import Link from "next/link";
import { ArrowRight } from "lucide-react";

import { backendFetch } from "@/lib/backend";
import type { Call, Page as PageData } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { Pagination } from "@/components/pagination";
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

const PAGE_SIZE = 15;

async function getCalls(params: {
  page: number;
  provider: string;
  direction: string;
  q: string;
}): Promise<PageData<Call>> {
  const qs = new URLSearchParams({
    page: String(params.page),
    page_size: String(PAGE_SIZE),
  });
  if (params.provider !== "all") qs.set("provider", params.provider);
  if (params.direction !== "all") qs.set("direction", params.direction);
  if (params.q) qs.set("q", params.q);

  const res = await backendFetch(`/calls?${qs.toString()}`);
  if (!res.ok) return { items: [], total: 0, page: params.page, page_size: PAGE_SIZE };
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
  const q = typeof searchParams.q === "string" ? searchParams.q.trim() : "";
  const page = Math.max(1, Number(searchParams.page) || 1);

  const data = await getCalls({ page, provider, direction, q });

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Calls"
        description="Every inbound and outbound call, with the captured context and transcript."
      />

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
          {data.items.length === 0 ? (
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
                {data.items.map((call) => (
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

      <Pagination
        page={data.page}
        pageSize={data.page_size}
        total={data.total}
        basePath="/calls"
        searchParams={{ provider, direction, q }}
      />
    </div>
  );
}
