import { cn } from "@/lib/utils";
import type { CallTranscriptTurn } from "@/lib/types";

export function TranscriptViewer({ turns }: { turns: CallTranscriptTurn[] }) {
  if (turns.length === 0) {
    return <p className="text-sm text-muted-foreground">No turns recorded for this call.</p>;
  }

  return (
    <div className="flex flex-col gap-3">
      {turns.map((turn) => {
        const isUser = turn.role === "user";
        return (
          <div key={turn.id} className={cn("flex flex-col gap-1", isUser ? "items-end" : "items-start")}>
            <div
              className={cn(
                "max-w-[75%] rounded-xl px-3 py-2 text-sm",
                isUser ? "bg-primary text-primary-foreground" : "bg-muted",
              )}
            >
              {turn.text}
            </div>
            <span className="text-xs text-muted-foreground">
              {turn.role} · {new Date(turn.ts).toLocaleTimeString()}
            </span>
          </div>
        );
      })}
    </div>
  );
}
