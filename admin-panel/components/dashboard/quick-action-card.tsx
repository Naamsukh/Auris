import Link from "next/link";
import type { LucideIcon } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";

export function QuickActionCard({
  icon: Icon,
  title,
  description,
  href,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  href: string;
}) {
  return (
    <Link href={href} className="group block">
      <Card className="h-full transition-colors group-hover:bg-accent/40">
        <CardContent className="flex flex-col gap-3">
          <div className="flex size-9 items-center justify-center rounded-lg border bg-background/50">
            <Icon className="size-4 text-muted-foreground transition-colors group-hover:text-foreground" strokeWidth={1.75} />
          </div>
          <div className="flex flex-col gap-0.5">
            <div className="text-sm font-medium">{title}</div>
            <div className="text-xs text-muted-foreground">{description}</div>
          </div>
        </CardContent>
      </Card>
    </Link>
  );
}
