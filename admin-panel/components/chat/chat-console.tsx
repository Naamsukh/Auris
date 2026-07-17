"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, RefreshCw, Send, Square } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { ChatMessage, ChatSessionDetail, ChatSessionListItem, ChatTurn } from "@/lib/types";

function formatTs(iso: string): string {
  try {
    return new Date(iso).toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export function ChatConsole() {
  const [sessions, setSessions] = useState<ChatSessionListItem[]>([]);
  const [current, setCurrent] = useState<ChatSessionDetail["session"] | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [loadingSessions, setLoadingSessions] = useState(true);

  async function fetchSessions() {
    setLoadingSessions(true);
    try {
      const res = await fetch("/api/chat/sessions?limit=50");
      if (res.ok) setSessions(await res.json());
    } finally {
      setLoadingSessions(false);
    }
  }

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data fetch on mount, not derived render state
    fetchSessions();
  }, []);

  async function selectSession(id: number) {
    const res = await fetch(`/api/chat/sessions/${id}`);
    if (!res.ok) {
      toast.error("Failed to load session");
      return;
    }
    const detail: ChatSessionDetail = await res.json();
    setCurrent(detail.session);
    setMessages(detail.messages);
  }

  async function startNewChat() {
    const res = await fetch("/api/chat/sessions", { method: "POST" });
    if (!res.ok) {
      toast.error("Failed to create session");
      return;
    }
    const session = await res.json();
    setCurrent(session);
    setMessages([]);
    fetchSessions();
  }

  async function endChat() {
    if (!current) return;
    const res = await fetch(`/api/chat/sessions/${current.id}/close`, { method: "POST" });
    if (!res.ok) {
      toast.error("Failed to end chat");
      return;
    }
    setCurrent(await res.json());
    fetchSessions();
  }

  async function sendMessage(e: React.FormEvent) {
    e.preventDefault();
    if (!current || !input.trim() || sending) return;
    const content = input.trim();
    setInput("");
    setSending(true);
    try {
      const res = await fetch(`/api/chat/sessions/${current.id}/messages`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      if (!res.ok) {
        toast.error("Failed to send message");
        return;
      }
      const turn: ChatTurn = await res.json();
      setMessages((prev) => [...prev, turn.user_message, turn.assistant_message]);
      fetchSessions();
    } finally {
      setSending(false);
    }
  }

  const isClosed = current?.closed_at != null;

  return (
    <div className="flex flex-1 gap-4 overflow-hidden">
      <div className="flex w-64 shrink-0 flex-col gap-2 overflow-hidden">
        <div className="flex gap-2">
          <Button size="sm" className="flex-1" onClick={startNewChat}>
            <Plus />
            New chat
          </Button>
          <Button size="icon-sm" variant="outline" onClick={fetchSessions} disabled={loadingSessions}>
            <RefreshCw className={loadingSessions ? "animate-spin" : ""} />
          </Button>
        </div>
        <div className="flex flex-1 flex-col gap-1 overflow-y-auto">
          {sessions.map((s) => (
            <button
              key={s.id}
              onClick={() => selectSession(s.id)}
              className={cn(
                "flex flex-col gap-0.5 rounded-md border px-3 py-2 text-left text-sm transition-colors hover:bg-muted",
                current?.id === s.id ? "border-ring bg-muted" : "border-transparent",
              )}
            >
              <span className="truncate font-medium">
                {s.title ?? `Session #${s.id}`}
                {s.closed_at && " · ended"}
              </span>
              <span className="text-xs text-muted-foreground">
                {formatTs(s.created_at)} · {s.message_count} msgs
              </span>
            </button>
          ))}
        </div>
      </div>

      <div className="flex flex-1 flex-col overflow-hidden rounded-xl border">
        {!current ? (
          <div className="flex flex-1 items-center justify-center text-sm text-muted-foreground">
            Start a new chat from the left.
          </div>
        ) : (
          <>
            <div className="flex items-center justify-between border-b px-4 py-3">
              <div>
                <div className="text-sm font-medium">
                  {current.title ?? `Session #${current.id}`}
                </div>
                <div className="text-xs text-muted-foreground">
                  Started {formatTs(current.created_at)}
                  {isClosed && " · ended"}
                </div>
              </div>
              {!isClosed && (
                <Button size="sm" variant="outline" onClick={endChat}>
                  <Square />
                  End chat
                </Button>
              )}
            </div>

            <div className="flex flex-1 flex-col gap-3 overflow-y-auto p-4">
              {messages.map((m) => (
                <MessageBubble key={m.id} message={m} />
              ))}
            </div>

            {isClosed ? (
              <div className="border-t px-4 py-3 text-center text-sm text-muted-foreground">
                This session has ended. Start a new chat to continue.
              </div>
            ) : (
              <form onSubmit={sendMessage} className="flex gap-2 border-t p-3">
                <Input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Ask a question or try to book a meeting"
                  disabled={sending}
                />
                <Button type="submit" disabled={sending || !input.trim()}>
                  <Send />
                </Button>
              </form>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  const isUser = message.role === "user";
  const toolName =
    (message.tool_call?.tool_calls as Array<{ function?: { name?: string } }> | undefined)?.[0]
      ?.function?.name ?? "tool";

  return (
    <div className={cn("flex flex-col gap-1", isUser ? "items-end" : "items-start")}>
      <div
        className={cn(
          "max-w-[75%] rounded-xl px-3 py-2 text-sm",
          isUser ? "bg-primary text-primary-foreground" : "bg-muted",
        )}
      >
        {message.content || <span className="italic opacity-70">(empty)</span>}
      </div>
      {message.latency_ms != null && (
        <span className="text-xs text-muted-foreground">
          {(message.latency_ms / 1000).toFixed(2)}s
        </span>
      )}
      {message.tool_call && (
        <details className="max-w-[75%] rounded-md border px-3 py-2 text-xs text-muted-foreground">
          <summary className="cursor-pointer select-none">🛠 {toolName}</summary>
          <pre className="mt-2 overflow-x-auto whitespace-pre-wrap">
            {JSON.stringify(message.tool_call, null, 2)}
          </pre>
          {message.tool_result && (
            <pre className="mt-2 overflow-x-auto whitespace-pre-wrap">
              {JSON.stringify(message.tool_result, null, 2)}
            </pre>
          )}
        </details>
      )}
    </div>
  );
}
