import Link from 'next/link';
import { ChevronRight, FileText } from 'lucide-react';
import type { ArticleSummary, SearchResult } from '@/types/help-articles';
import { articleHref } from '@/shared/help-articles/links';

const rowClass =
  'group flex items-start gap-3 px-4 py-3.5 transition-colors hover:bg-slate-50 focus-visible:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[#1976D2]/40 sm:px-5';

export function ArticleList({ articles, showFolder = false }: { articles: ArticleSummary[]; showFolder?: boolean }) {
  return (
    <ul className="divide-y divide-slate-100">
      {articles.map((article) => (
        <li key={article.id}>
          <Link href={articleHref(article.id)} className={rowClass}>
            <FileText className="mt-0.5 h-4 w-4 shrink-0 text-slate-400 group-hover:text-[#1976D2]" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-slate-900 group-hover:text-[#1976D2]">{article.title}</span>
              {showFolder && (
                <span className="mt-0.5 block truncate text-xs text-slate-500">
                  {article.group.name} › {article.folder.name}
                </span>
              )}
            </span>
            <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-slate-300 group-hover:text-[#1976D2]" aria-hidden />
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function SearchResultList({ results }: { results: SearchResult[] }) {
  return (
    <ul className="divide-y divide-slate-100">
      {results.map(({ article, snippet }) => (
        <li key={article.id}>
          <Link href={articleHref(article.id)} className={rowClass}>
            <FileText className="mt-0.5 h-4 w-4 shrink-0 text-slate-400 group-hover:text-[#1976D2]" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-slate-900 group-hover:text-[#1976D2]">{article.title}</span>
              <span className="mt-0.5 block truncate text-xs text-slate-500">
                {article.group.name} › {article.folder.name}
              </span>
              {snippet.length > 0 && (
                <span className="mt-1.5 line-clamp-2 block text-[13px] leading-5 text-slate-600">
                  {snippet.map((part, i) =>
                    part.match ? (
                      <mark key={i} className="rounded-sm bg-[#1976D2]/10 font-semibold text-slate-900">
                        {part.text}
                      </mark>
                    ) : (
                      <span key={i}>{part.text}</span>
                    )
                  )}
                </span>
              )}
            </span>
            <ChevronRight className="mt-0.5 h-4 w-4 shrink-0 text-slate-300 group-hover:text-[#1976D2]" aria-hidden />
          </Link>
        </li>
      ))}
    </ul>
  );
}
