import { backendFetch } from "@/lib/backend";
import type { Booking, Page as PageData } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { Pagination } from "@/components/pagination";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

const PAGE_SIZE = 15;

async function getBookings(page: number): Promise<PageData<Booking>> {
  const res = await backendFetch(`/bookings?page=${page}&page_size=${PAGE_SIZE}`);
  if (!res.ok) return { items: [], total: 0, page, page_size: PAGE_SIZE };
  return res.json();
}

function formatDt(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export default async function BookingsPage(props: PageProps<"/bookings">) {
  const searchParams = await props.searchParams;
  const page = Math.max(1, Number(searchParams.page) || 1);
  const data = await getBookings(page);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Bookings"
        description="Appointments captured by the booking agent during calls."
      />

      <Card>
        <CardContent className="px-0">
          {data.items.length === 0 ? (
            <div className="py-10 text-center text-sm text-muted-foreground">No bookings yet.</div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Requested</TableHead>
                  <TableHead>Caller</TableHead>
                  <TableHead>Phone</TableHead>
                  <TableHead>Reason</TableHead>
                  <TableHead>Call SID</TableHead>
                  <TableHead>Created</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.items.map((b) => (
                  <TableRow key={b.id}>
                    <TableCell className="whitespace-nowrap">{formatDt(b.requested_dt)}</TableCell>
                    <TableCell>{b.caller_name}</TableCell>
                    <TableCell>{b.caller_phone ?? "—"}</TableCell>
                    <TableCell className="max-w-xs truncate">{b.reason}</TableCell>
                    <TableCell className="font-mono text-xs">{b.call_sid ?? "—"}</TableCell>
                    <TableCell className="whitespace-nowrap">{formatDt(b.created_at)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <Pagination page={data.page} pageSize={data.page_size} total={data.total} basePath="/bookings" />
    </div>
  );
}
