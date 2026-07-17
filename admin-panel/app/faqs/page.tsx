import { backendFetch } from "@/lib/backend";
import type { Faq } from "@/lib/types";
import { FaqManager } from "@/components/faqs/faq-manager";

async function getFaqs(): Promise<Faq[]> {
  const res = await backendFetch("/faqs");
  if (!res.ok) return [];
  return res.json();
}

export default async function FaqsPage() {
  const faqs = await getFaqs();

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">FAQs</h1>
        <p className="text-sm text-muted-foreground">
          Persisted to Postgres and embedded (OpenAI) into pgvector for retrieval during calls.
        </p>
      </div>
      <FaqManager initialFaqs={faqs} />
    </div>
  );
}
