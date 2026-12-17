'use client';

import { useEffect, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2, Search, X } from 'lucide-react';

interface ArticleSearchBoxProps {
  /** Query from the URL (source of truth for deep links and back/forward). */
  initialQuery: string;
  /** Page the search runs on. */
  basePath: string;
  /** Other URL params to keep (e.g. the selected folder). */
  preserve?: Record<string, string>;
  placeholder?: string;
  label?: string;
}

const DEBOUNCE_MS = 300;

function buildUrl(basePath: string, query: string, preserve: Record<string, string>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(preserve)) if (value) params.set(key, value);
  const trimmed = query.trim();
  if (trimmed) params.set('q', trimmed);
  const qs = params.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}

/** Search input that keeps the query in the URL; works as a plain GET form without JS. */
export function ArticleSearchBox({ initialQuery, basePath, preserve = {}, placeholder = 'Search by title, topic or keyword', label = 'Search help articles' }: ArticleSearchBoxProps) {
  const router = useRouter();
  const [value, setValue] = useState(initialQuery);
  const [lastInitial, setLastInitial] = useState(initialQuery);
  const [navigatedTo, setNavigatedTo] = useState(initialQuery.trim());
  const [isPending, startTransition] = useTransition();

  // Follow URL changes from back/forward or links, but never clobber typing.
  if (initialQuery !== lastInitial) {
    setLastInitial(initialQuery);
    if (initialQuery.trim() !== navigatedTo) {
      setValue(initialQuery);
      setNavigatedTo(initialQuery.trim());
    }
  }

  const preserveKey = JSON.stringify(preserve);
  useEffect(() => {
    const trimmed = value.trim();
    if (trimmed === navigatedTo) return;
    const timer = window.setTimeout(() => {
      setNavigatedTo(trimmed);
      startTransition(() => router.replace(buildUrl(basePath, trimmed, JSON.parse(preserveKey)), { scroll: false }));
    }, DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [value, navigatedTo, basePath, preserveKey, router]);

  const submitNow = (next: string, mode: 'push' | 'replace') => {
    const trimmed = next.trim();
    setNavigatedTo(trimmed);
    startTransition(() => {
      const url = buildUrl(basePath, trimmed, preserve);
      if (mode === 'push') router.push(url, { scroll: false });
      else router.replace(url, { scroll: false });
    });
  };

  return (
    <form
      role="search"
      action={basePath}
      method="get"
      onSubmit={(event) => {
        event.preventDefault();
        submitNow(value, 'push');
      }}
      className="relative w-full"
    >
      {Object.entries(preserve).map(([key, val]) => (val ? <input key={key} type="hidden" name={key} value={val} /> : null))}
      <label htmlFor="help-article-search" className="sr-only">
        {label}
      </label>
      <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden />
      <input
        id="help-article-search"
        name="q"
        type="search"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        placeholder={placeholder}
        autoComplete="off"
        maxLength={200}
        className="w-full rounded-xl border border-slate-300 bg-white py-3 pl-11 pr-20 text-sm text-slate-900 shadow-sm outline-none transition-all placeholder:text-slate-400 focus:border-[#1976D2] focus:ring-2 focus:ring-[#1976D2]/20 [&::-webkit-search-cancel-button]:hidden"
      />
      <div className="absolute right-2 top-1/2 flex -translate-y-1/2 items-center gap-1">
        {isPending && <Loader2 className="h-4 w-4 animate-spin text-slate-400 motion-reduce:animate-none" aria-label="Searching" />}
        {value && (
          <button
            type="button"
            onClick={() => {
              setValue('');
              submitNow('', 'push');
            }}
            className="rounded-lg p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-700 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40"
            aria-label="Clear search"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
    </form>
  );
}
