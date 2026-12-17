import type { ArticleHeading } from '@/types/help-articles';

export function TableOfContents({ headings, id }: { headings: ArticleHeading[]; id: string }) {
  return (
    <nav aria-labelledby={id}>
      <p id={id} className="mb-2 text-[11px] font-extrabold uppercase tracking-widest text-slate-400">
        On this page
      </p>
      <ul className="space-y-1 border-l border-slate-200">
        {headings.map((heading) => (
          <li key={heading.id}>
            <a
              href={`#${heading.id}`}
              className={`-ml-px block border-l border-transparent py-1 text-[13px] leading-5 text-slate-500 transition-colors hover:border-[#1976D2] hover:text-[#1976D2] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40 ${heading.depth === 3 ? 'pl-6' : 'pl-3'}`}
            >
              {heading.text}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
