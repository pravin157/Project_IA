import Link from 'next/link';
import { ChevronRight, FileText } from 'lucide-react';
import type { SemanticResult } from '@/types/help-articles';
import { articleHref } from '@/shared/help-articles/links';

const rowClass =
  'group flex items-start gap-3 px-4 py-4 transition-colors hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#1976D2]/40 sm:px-5';

/** Results of the meaning-based search: article, best-matching section, passage and screenshots. */
export function SemanticResultList({ results }: { results: SemanticResult[] }) {
  return (
    <ol className="divide-y divide-slate-100">
      {results.map(({ article, section, snippet, images }, index) => (
        <li key={article.id}>
          <Link href={articleHref(article.id)} className={rowClass}>
            <FileText className="mt-0.5 h-4 w-4 shrink-0 text-slate-400 group-hover:text-[#1976D2]" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-semibold text-slate-900 group-hover:text-[#1976D2]">{article.title}</span>
                {index === 0 && (
                  <span className="rounded-full bg-[#1976D2]/10 px-2 py-0.5 text-[11px] font-semibold text-[#1976D2]">Best match</span>
                )}
              </span>
              <span className="mt-0.5 block truncate text-xs text-slate-500">
                {article.group.name} › {article.folder.name}
                {section.length > 0 && <> · <span className="font-medium text-slate-600">{section[section.length - 1]}</span></>}
              </span>
              {snippet && <span className="mt-1.5 line-clamp-3 block text-[13px] leading-5 text-slate-600">{snippet}</span>}
              {images.length > 0 && (
                <span className="mt-2.5 flex gap-2" aria-hidden>
                  {images.map((image) => (
                    // eslint-disable-next-line @next/next/no-img-element -- authenticated proxy for stored screenshots
                    <img
                      key={image.src}
                      src={image.src}
                      alt=""
                      loading="lazy"
                      decoding="async"
                      className="h-16 w-28 rounded-md border border-slate-200 bg-slate-50 object-cover object-top"
                    />
                  ))}
                </span>
              )}
            </span>
            <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-slate-300 group-hover:text-[#1976D2]" aria-hidden />
          </Link>
        </li>
      ))}
    </ol>
  );
}
