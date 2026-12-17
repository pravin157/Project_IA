'use client';

import { useRouter } from 'next/navigation';
import { useTransition } from 'react';

interface FolderFilterProps {
  basePath: string;
  groups: Array<{ key: string; name: string; folders: Array<{ key: string; name: string; count: number }> }>;
  value: string;
  query: string;
}

/** Category filter for the management table; the selection lives in the URL. */
export function FolderFilter({ basePath, groups, value, query }: FolderFilterProps) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();

  return (
    <div className="w-full sm:w-72">
      <label htmlFor="manage-folder-filter" className="sr-only">
        Filter by category
      </label>
      <select
        id="manage-folder-filter"
        value={value}
        aria-busy={isPending}
        onChange={(event) => {
          const params = new URLSearchParams();
          if (query) params.set('q', query);
          if (event.target.value) params.set('folder', event.target.value);
          const qs = params.toString();
          startTransition(() => router.push(qs ? `${basePath}?${qs}` : basePath, { scroll: false }));
        }}
        className="w-full rounded-xl border border-slate-300 bg-white px-3 py-3 text-sm text-slate-900 shadow-sm outline-none focus:border-[#1976D2] focus:ring-2 focus:ring-[#1976D2]/20"
      >
        <option value="">All categories</option>
        {groups.map((group) => (
          <optgroup key={group.key} label={group.name}>
            {group.folders.map((folder) => (
              <option key={folder.key} value={folder.key}>
                {folder.name} ({folder.count})
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </div>
  );
}
