import Link from "next/link";
import { AudioWaveform } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

/**
 * Apaleo is the only way in — there are no local passwords to manage, and the
 * hotelier's Apaleo account is what identifies their workspace. The same link
 * both installs the app and signs an existing customer back in.
 *
 * A Server Component: the whole page is a link plus any error the callback
 * bounced back, so there is nothing for the client to do.
 */
export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const { error } = await searchParams;

  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-6 p-6">
      <div className="flex items-center gap-2.5">
        <div className="flex size-9 items-center justify-center rounded-lg border bg-card">
          <AudioWaveform className="size-4.5" />
        </div>
        <div className="flex flex-col leading-tight">
          <span className="text-sm font-semibold">Auris</span>
          <span className="text-[11px] text-muted-foreground">Control Panel</span>
        </div>
      </div>
      <Card className="w-full max-w-sm">
        <CardHeader>
          <CardTitle>Sign in</CardTitle>
          <CardDescription>
            Connect your Apaleo account to manage your hotel&apos;s voice agent.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {error && <p className="text-sm text-destructive">{error}</p>}
          <Button className="w-full" render={<Link href="/api/oauth/login" prefetch={false} />}>
            Sign in with Apaleo
          </Button>
          <p className="text-[11px] text-muted-foreground">
            You&apos;ll be redirected to Apaleo to approve access. We never see your Apaleo
            password.
          </p>
        </CardContent>
      </Card>
    </div>
  );
}
