import Link from "next/link";
import type { LucideIcon } from "lucide-react";
import { ArrowRight } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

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
        <div className="mb-2 flex size-9 items-center justify-center rounded-lg bg-muted">
          <Icon className="size-4.5 text-foreground" />
        </div>
        <CardTitle>{title}</CardTitle>
        <CardDescription>{description}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col justify-between gap-4">
        <ul className="flex flex-col gap-3">
          {features.map((feature) => (
            <li key={feature.label} className="flex items-center gap-2 text-sm text-muted-foreground">
              <feature.icon className="size-4 shrink-0" />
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
