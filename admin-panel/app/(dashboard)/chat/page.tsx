import { PageHeader } from "@/components/page-header";
import { ChatConsole } from "@/components/chat/chat-console";

export default function ChatPage() {
  return (
    // Fixed height: header bar (3.5rem) + content padding (3rem) + page header
    // block (~3.5rem incl. gap) subtracted from the small viewport height, so
    // the console fills the rest and scrolls internally instead of the page.
    <div className="flex h-[calc(100svh-10.5rem)] flex-col gap-4">
      <PageHeader
        title="Chat"
        description="Text-only chat with persistent sessions — mirrors the voice agent (pgvector-retrieved FAQs + submit_booking tool) without STT/TTS."
      />
      <ChatConsole />
    </div>
  );
}
