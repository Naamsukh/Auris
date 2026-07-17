import { ChatConsole } from "@/components/chat/chat-console";

export default function ChatPage() {
  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Chat</h1>
        <p className="text-sm text-muted-foreground">
          Text-only chat with persistent sessions — mirrors the voice agent (pgvector-retrieved
          FAQs + submit_booking tool) without STT/TTS.
        </p>
      </div>
      <ChatConsole />
    </div>
  );
}
