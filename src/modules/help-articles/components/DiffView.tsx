'use client';

import { useMemo } from 'react';
import { diffLines, toHunks } from '@/shared/help-articles/diff';

export function DiffView({ before, after }: { before: string; after: string }) {
  const diff = useMemo(() => diffLines(before, after), [before, after]);
  const hunks = useMemo(() => toHunks(diff.lines, 3), [diff]);

  if (hunks.length === 0) {
    return <p className="px-4 py-8 text-center text-sm text-slate-500">No changes yet. Edit the article to see the differences here.</p>;
  }

  return (
    <div>
      <p className="border-b border-slate-100 px-4 py-2.5 text-xs font-semibold text-slate-600">
        <span className="text-emerald-700">+{diff.added} added</span> · <span className="text-rose-700">−{diff.removed} removed</span> lines
      </p>
      <div className="custom-scrollbar max-h-[60vh] overflow-auto font-mono text-[12px] leading-5" role="region" aria-label="Changes compared with the original">
        {hunks.map((hunk, h) => (
          <div key={h} className={h > 0 ? 'border-t border-dashed border-slate-200' : ''}>
            {hunk.lines.map((line, i) => {
              const tone =
                line.type === 'add' ? 'bg-emerald-50 text-emerald-900' : line.type === 'remove' ? 'bg-rose-50 text-rose-900' : 'text-slate-600';
              const sign = line.type === 'add' ? '+' : line.type === 'remove' ? '−' : ' ';
              return (
                <div key={i} className={`flex ${tone}`}>
                  <span className="w-10 shrink-0 select-none border-r border-slate-200/70 pr-2 text-right text-slate-400">{line.oldNumber ?? ''}</span>
                  <span className="w-10 shrink-0 select-none border-r border-slate-200/70 pr-2 text-right text-slate-400">{line.newNumber ?? ''}</span>
                  <span className="w-5 shrink-0 select-none text-center font-bold" aria-hidden>{sign}</span>
                  <span className="sr-only">{line.type === 'add' ? 'Added:' : line.type === 'remove' ? 'Removed:' : ''}</span>
                  <span className="min-w-0 flex-1 whitespace-pre-wrap break-words pr-4">{line.text || ' '}</span>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
