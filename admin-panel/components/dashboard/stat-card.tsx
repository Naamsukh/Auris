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
      <CardContent className="flex flex-col gap-4">
        <div className="flex size-9 items-center justify-center rounded-lg border bg-background/50">
          <Icon className="size-4 text-muted-foreground" strokeWidth={1.75} />
        </div>
        <div className="flex flex-col gap-1">
          <div className={cn("text-3xl font-semibold tracking-tight tabular-nums", valueClassName)}>
            {value}
          </div>
          <div className="text-[11px] font-medium tracking-[0.08em] text-muted-foreground uppercase">
            {label}
          </div>
        </div>
        {sublabel && (
          <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
            {SublabelIcon && <SublabelIcon className="size-3" strokeWidth={1.75} />}
            {sublabel}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
