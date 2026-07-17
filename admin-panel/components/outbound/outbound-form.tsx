"use client";

import { useState } from "react";
import { toast } from "sonner";
import { PhoneOutgoing } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { Personality } from "@/lib/types";

const PROVIDERS = ["telnyx", "twilio"] as const;

export function OutboundForm({ personalities }: { personalities: Personality[] }) {
  const [provider, setProvider] = useState<(typeof PROVIDERS)[number]>("telnyx");
  const [personality, setPersonality] = useState(personalities[0]?.key ?? "");
  const [toNumber, setToNumber] = useState("");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!toNumber.trim()) {
      toast.error("Phone number required");
      return;
    }
    setPending(true);
    setResult(null);
    try {
      const res = await fetch("/api/admin/outbound", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ to_number: toNumber.trim(), provider, personality }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast.error(data.detail ?? "Failed to place call");
        return;
      }
      toast.success(`Call placed via ${data.provider}`);
      setResult(`SID: ${data.call_sid}`);
    } finally {
      setPending(false);
    }
  }

  return (
    <Card>
      <CardContent>
        <form className="flex flex-col gap-5" onSubmit={handleSubmit}>
          <div className="flex flex-col gap-2">
            <Label>Provider</Label>
            <div className="flex gap-2">
              {PROVIDERS.map((p) => (
                <Button
                  key={p}
                  type="button"
                  variant={provider === p ? "default" : "outline"}
                  onClick={() => setProvider(p)}
                  className="capitalize"
                >
                  {p}
                </Button>
              ))}
            </div>
          </div>

          <div className="flex flex-col gap-2">
            <Label>Personality</Label>
            <Select value={personality} onValueChange={(value) => value && setPersonality(value)}>
              <SelectTrigger className="w-full">
                <SelectValue placeholder="Select a personality" />
              </SelectTrigger>
              <SelectContent>
                {personalities.map((p) => (
                  <SelectItem key={p.key} value={p.key}>
                    {p.name} ({p.provider})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="flex flex-col gap-2">
            <Label htmlFor="to-number">Phone number (E.164)</Label>
            <Input
              id="to-number"
              placeholder="+14155550123"
              value={toNumber}
              onChange={(e) => setToNumber(e.target.value)}
            />
          </div>

          <Button type="submit" disabled={pending}>
            <PhoneOutgoing />
            {pending ? "Placing call…" : "Place call"}
          </Button>

          {result && <p className="text-sm text-muted-foreground">{result}</p>}
        </form>
      </CardContent>
    </Card>
  );
}
