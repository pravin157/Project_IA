import Link from 'next/link';
import { ChevronDown, FolderOpen, Layers } from 'lucide-react';
import type { ArticleCategory } from '@/types/help-articles';
import { HELP_ARTICLES_BASE_PATH } from '@/shared/help-articles/links';

interface CategoryNavProps {
  categories: ArticleCategory[];
  activeFolderKey: string | null;
  activeGroupKey: string | null;
  totalArticles: number;
  basePath?: string;
}

/** Expandable group → folder navigation with counts from the actual corpus. */
export function CategoryNav({ categories, activeFolderKey, activeGroupKey, totalArticles, basePath = HELP_ARTICLES_BASE_PATH }: CategoryNavProps) {
  const allActive = !activeFolderKey && !activeGroupKey;
  const linkBase = 'flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-[13px] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40';
  const linkClass = (active: boolean) =>
    `${linkBase} ${active ? 'bg-[#1976D2] font-semibold text-white shadow-sm shadow-[#1976D2]/25' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'}`;
  const countClass = (active: boolean) => `shrink-0 text-[11px] font-semibold tabular-nums ${active ? 'text-white/80' : 'text-slate-400'}`;

  return (
    <nav aria-label="Article categories" className="space-y-1">
      <Link href={basePath} className={linkClass(allActive)} aria-current={allActive ? 'page' : undefined}>
        <span className="flex items-center gap-2">
          <Layers className="h-4 w-4 shrink-0" aria-hidden />
          All categories
        </span>
        <span className={countClass(allActive)}>{totalArticles}</span>
      </Link>
      {categories.map((group) => {
        const containsActive = group.key === activeGroupKey || group.folders.some((f) => f.key === activeFolderKey);
        const groupActive = group.key === activeGroupKey && !activeFolderKey;
        return (
          <details key={group.key} open={containsActive || categories.length <= 1 || group === categories[0]} className="group/details pt-2">
            <summary className="flex cursor-pointer list-none items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-[11px] font-extrabold uppercase tracking-widest text-slate-400 hover:text-slate-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40 [&::-webkit-details-marker]:hidden">
              <span className="truncate">{group.name}</span>
              <ChevronDown className="h-3.5 w-3.5 shrink-0 transition-transform group-open/details:rotate-180 motion-reduce:transition-none" aria-hidden />
            </summary>
            <ul className="mt-1 space-y-0.5">
              <li>
                <Link href={`${basePath}?group=${encodeURIComponent(group.key)}`} className={linkClass(groupActive)} aria-current={groupActive ? 'page' : undefined}>
                  <span className="truncate">All in {group.name}</span>
                  <span className={countClass(groupActive)}>{group.articleCount}</span>
                </Link>
              </li>
              {group.folders.map((folder) => {
                const active = folder.key === activeFolderKey;
                return (
                  <li key={folder.key}>
                    <Link href={`${basePath}?folder=${encodeURIComponent(folder.key)}`} className={linkClass(active)} aria-current={active ? 'page' : undefined}>
                      <span className="flex min-w-0 items-center gap-2">
                        <FolderOpen className={`h-3.5 w-3.5 shrink-0 ${active ? 'text-white' : 'text-slate-400'}`} aria-hidden />
                        <span className="truncate">{folder.name}</span>
                      </span>
                      <span className={countClass(active)}>{folder.articleCount}</span>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </details>
        );
      })}
    </nav>
  );
}
