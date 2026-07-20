import { backendFetch } from "@/lib/backend";
import type { Faq } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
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
      <PageHeader
        title="FAQs"
        description="Persisted to Postgres and embedded (OpenAI) into pgvector for retrieval during calls."
      />
      <FaqManager initialFaqs={faqs} />
    </div>
  );
}
