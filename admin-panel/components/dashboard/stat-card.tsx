import type { LucideIcon } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export function StatCard({
  icon: Icon,
  value,
  label,
  sublabel,
  sublabelIcon: SublabelIcon,
  valueClassName,
}: {
  icon: LucideIcon;
  value: React.ReactNode;
  label: string;
  sublabel?: string;
  sublabelIcon?: LucideIcon;
  valueClassName?: string;
}) {
  return (
    <Card>
      <CardContent className="flex flex-col gap-3">
        <div className="flex size-9 items-center justify-center rounded-lg bg-muted">
          <Icon className="size-4.5 text-foreground" />
        </div>
        <div className={cn("text-2xl font-semibold tracking-tight", valueClassName)}>{value}</div>
        <div className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          {label}
        </div>
        {sublabel && (
          <div className="flex items-center gap-1 text-xs text-muted-foreground">
            {SublabelIcon && <SublabelIcon className="size-3" />}
            {sublabel}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
