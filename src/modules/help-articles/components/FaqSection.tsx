import Link from 'next/link';
import { articleHref } from '@/shared/help-articles/links';

/** Fixed list: each question opens the article that answers it. */
export const FAQS = [
  { question: 'How do I add or import leads?', articleId: '1060000155983' },
  { question: 'How do I convert a lead into a client?', articleId: '1060000097102' },
  { question: 'How do I create and send a proposal?', articleId: '1060000155647' },
] as const;

/** `articleIds`: articles that exist, so a question never leads to a removed one. */
export function FaqSection({ articleIds }: { articleIds: { has(id: string): boolean } }) {
  const faqs = FAQS.filter((faq) => articleIds.has(faq.articleId));
  if (faqs.length === 0) return null;
  return (
    <ul aria-label="Frequently asked questions" className="mb-6 flex flex-col gap-x-6 gap-y-2 px-1 text-sm sm:flex-row sm:flex-wrap">
      {faqs.map((faq) => (
        <li key={faq.articleId}>
          <Link
            href={articleHref(faq.articleId)}
            className="rounded text-slate-600 hover:text-[#1976D2] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40"
          >
            {faq.question}
          </Link>
        </li>
      ))}
    </ul>
  );
}
