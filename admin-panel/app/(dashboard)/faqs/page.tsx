import { backendFetch } from "@/lib/backend";
import type { Faq, Page as PageData } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { Pagination } from "@/components/pagination";
import { FaqManager } from "@/components/faqs/faq-manager";

const PAGE_SIZE = 10;

async function getFaqs(page: number): Promise<PageData<Faq>> {
  const res = await backendFetch(`/faqs?page=${page}&page_size=${PAGE_SIZE}`);
  if (!res.ok) return { items: [], total: 0, page, page_size: PAGE_SIZE };
  return res.json();
}

export default async function FaqsPage(props: PageProps<"/faqs">) {
  const searchParams = await props.searchParams;
  const page = Math.max(1, Number(searchParams.page) || 1);
  const data = await getFaqs(page);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="FAQs"
        description="Persisted to Postgres and embedded (OpenAI) into pgvector for retrieval during calls."
      />
      <FaqManager initialFaqs={data.items} total={data.total} />
      <Pagination page={data.page} pageSize={data.page_size} total={data.total} basePath="/faqs" />
    </div>
  );
}
