import { backendFetch } from "@/lib/backend";
import type { Booking } from "@/lib/types";
import { Card, CardContent } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

async function getBookings(): Promise<Booking[]> {
  const res = await backendFetch("/bookings");
  if (!res.ok) return [];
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

export default async function BookingsPage() {
  const bookings = await getBookings();

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Bookings</h1>
        <p className="text-sm text-muted-foreground">
          Appointments captured by the booking agent during calls.
        </p>
      </div>

      <Card>
        <CardContent className="px-0">
          {bookings.length === 0 ? (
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
                {bookings.map((b) => (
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
    </div>
  );
}
