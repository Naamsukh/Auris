import Link from "next/link";
import type { LucideIcon } from "lucide-react";
import { ArrowRight } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";

export function FeaturePanel({
  icon: Icon,
  title,
  description,
  features,
  ctaLabel,
  href,
}: {
  icon: LucideIcon;
  title: string;
  description: string;
  features: { icon: LucideIcon; label: string }[];
  ctaLabel: string;
  href: string;
}) {
  return (
    <Card className="flex h-full flex-col">
      <CardHeader>
        <div className="flex items-center gap-3">
          <div className="flex size-9 shrink-0 items-center justify-center rounded-lg border bg-background/50">
            <Icon className="size-4 text-muted-foreground" strokeWidth={1.75} />
          </div>
          <div className="flex flex-col gap-0.5">
            <CardTitle className="text-sm">{title}</CardTitle>
            <CardDescription className="text-xs">{description}</CardDescription>
          </div>
        </div>
      </CardHeader>
      <Separator />
      <CardContent className="flex flex-1 flex-col justify-between gap-5">
        <ul className="flex flex-col gap-3.5">
          {features.map((feature) => (
            <li
              key={feature.label}
              className="flex items-center gap-2.5 text-[13px] text-muted-foreground"
            >
              <feature.icon className="size-4 shrink-0" strokeWidth={1.75} />
              {feature.label}
            </li>
          ))}
        </ul>
        <Button variant="outline" className="w-full" render={<Link href={href} />}>
          {ctaLabel}
          <ArrowRight />
        </Button>
      </CardContent>
    </Card>
  );
}
