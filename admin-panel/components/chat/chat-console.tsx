"use client";

import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Plus, RefreshCw, Send, Square } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { ChatMessage, ChatSessionDetail, ChatSessionListItem } from "@/lib/types";

type DisplayMessage = ChatMessage & { streaming?: boolean };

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

/** Parses a Server-Sent Events response body, dispatching each frame's JSON
 * payload to the handler registered for its event name as it arrives — the
 * frames stream in incrementally, they aren't buffered until the response ends. */
// eslint-disable-next-line @typescript-eslint/no-explicit-any -- each handler narrows its own event's payload shape
async function consumeSSE(response: Response, handlers: Record<string, (data: any) => void>) {
  const reader = response.body?.getReader();
  if (!reader) return;
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      let event = "message";
      let data = "";
      for (const line of frame.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).trim();
      }
      if (!data) continue;
      try {
        handlers[event]?.(JSON.parse(data));
      } catch {
        // malformed frame — skip rather than crash the stream
      }
    }
  }
}

export function ChatConsole() {
  const [sessions, setSessions] = useState<ChatSessionListItem[]>([]);
  const [current, setCurrent] = useState<ChatSessionDetail["session"] | null>(null);
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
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
    const sessionId = current.id;
    setInput("");
    setSending(true);

    // Optimistic bubbles: the user message renders instantly (no network
    // wait), and an empty streaming assistant bubble shows a typing
    // indicator until the first token arrives.
    const tempUserId = -Date.now();
    const tempAssistantId = tempUserId - 1;
    setMessages((prev) => [
      ...prev,
      {
        id: tempUserId,
        session_id: sessionId,
        role: "user",
        content,
        tool_call: null,
        tool_result: null,
        latency_ms: null,
        created_at: new Date().toISOString(),
      },
      {
        id: tempAssistantId,
        session_id: sessionId,
        role: "assistant",
        content: "",
        tool_call: null,
        tool_result: null,
        latency_ms: null,
        created_at: new Date().toISOString(),
        streaming: true,
      },
    ]);

    try {
      const res = await fetch(`/api/chat/sessions/${sessionId}/messages/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      });
      if (!res.ok || !res.body) {
        toast.error("Failed to send message");
        setMessages((prev) => prev.filter((m) => m.id !== tempAssistantId && m.id !== tempUserId));
        return;
      }

      await consumeSSE(res, {
        user_message: (data: ChatMessage) => {
          setMessages((prev) => prev.map((m) => (m.id === tempUserId ? data : m)));
        },
        token: (data: { text: string }) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId ? { ...m, content: m.content + data.text } : m,
            ),
          );
        },
        done: (data: ChatMessage) => {
          setMessages((prev) => prev.map((m) => (m.id === tempAssistantId ? data : m)));
          fetchSessions();
        },
        error: (data: { message: string }) => {
          toast.error(data.message || "Chat handler error");
          setMessages((prev) =>
            prev.map((m) =>
              m.id === tempAssistantId
                ? { ...m, content: m.content || "Something went wrong.", streaming: false }
                : m,
            ),
          );
        },
      });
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

function TypingIndicator() {
  return (
    <span className="flex items-center gap-1 py-1">
      <span className="size-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.3s]" />
      <span className="size-1.5 animate-bounce rounded-full bg-current [animation-delay:-0.15s]" />
      <span className="size-1.5 animate-bounce rounded-full bg-current" />
    </span>
  );
}

function MessageBubble({ message }: { message: DisplayMessage }) {
  const isUser = message.role === "user";
  const toolName =
    (message.tool_call?.tool_calls as Array<{ function?: { name?: string } }> | undefined)?.[0]
      ?.function?.name ?? "tool";
  const isTyping = message.streaming && message.content === "";

  return (
    <div className={cn("flex flex-col gap-1", isUser ? "items-end" : "items-start")}>
      <div
        className={cn(
          "max-w-[75%] rounded-xl px-3 py-2 text-sm",
          isUser ? "bg-primary text-primary-foreground" : "bg-muted",
        )}
      >
        {isTyping ? (
          <TypingIndicator />
        ) : (
          <>
            {message.content}
            {message.streaming && (
              <span className="ml-0.5 inline-block h-3.5 w-[2px] translate-y-[2px] animate-pulse bg-current" />
            )}
          </>
        )}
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
