'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { useRouter } from 'next/navigation';
import { AlertTriangle, CheckCircle2, Loader2, RefreshCw, SearchCheck } from 'lucide-react';
import type { KbSyncState, KbSyncSummary } from '@/types/help-articles';
import { fetchSyncState, startSync } from '@/api/help-articles/helpArticlesApi';
import { buttonPrimary, buttonSecondary } from './ui';

const POLL_MS = 2000;

function timeAgo(seconds: number | undefined): string {
  if (!seconds) return '';
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 60) return 'just now';
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return new Date(seconds * 1000).toLocaleDateString();
}

function countText(summary: KbSyncSummary): string {
  const c = summary.counts ?? {};
  const parts = [
    c.added ? `${c.added} new` : null,
    c.updated ? `${c.updated} updated` : null,
    c.moved ? `${c.moved} moved` : null,
    c.archived ? `${c.archived} removed` : null,
  ].filter(Boolean);
  return parts.length ? parts.join(', ') : 'no changes';
}

function changeTotal(summary: KbSyncSummary): number {
  const c = summary.counts ?? {};
  return (c.added ?? 0) + (c.updated ?? 0) + (c.moved ?? 0) + (c.archived ?? 0);
}

const KIND_LABEL = { added: 'New', updated: 'Updated', moved: 'Moved', archived: 'Removed' } as const;

/**
 * "Sync now" for editors: pulls new and changed articles from the public
 * Freshdesk portal into the site and updates the search index. "Check for
 * updates" runs the same comparison without changing anything.
 */
export function SyncNowButton() {
  const router = useRouter();
  const [state, setState] = useState<KbSyncState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const wasRunning = useRef(false);

  const refresh = useCallback(async () => {
    const result = await fetchSyncState();
    if (!result.ok) {
      setError(result.error.message);
      return null;
    }
    setError(null);
    setState(result.data);
    return result.data;
  }, []);

  useEffect(() => {
    // Initial load; the poller below takes over while a sync is running.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refresh();
  }, [refresh]);

  const running = !!state?.running;
  useEffect(() => {
    if (!running) {
      if (wasRunning.current) {
        wasRunning.current = false;
        const last = state?.last;
        // New or changed articles: re-render the server pages with the new content.
        if (last && !last.dryRun && changeTotal(last) > 0) router.refresh();
      }
      return;
    }
    wasRunning.current = true;
    const timer = window.setInterval(() => void refresh(), POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, refresh, router, state?.last]);

  const begin = async (dryRun: boolean) => {
    setStarting(true);
    setError(null);
    const result = await startSync(dryRun);
    setStarting(false);
    if (!result.ok) {
      setError(result.error.message);
      return;
    }
    setState(result.data);
  };

  const last = state?.last ?? null;
  const job = state?.job ?? null;
  const busy = running || starting;
  const checking = !!job?.dryRun;
  const pending = last?.dryRun && last.status !== 'failed' ? changeTotal(last) : 0;
  const percent = job?.total ? Math.round(((job.done ?? 0) / job.total) * 100) : null;

  return (
    <section aria-labelledby="freshdesk-sync-title" className="rounded-2xl border border-slate-200/90 bg-white p-4 shadow-sm">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h2 id="freshdesk-sync-title" className="text-sm font-bold text-slate-900">
            Freshdesk sync
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            {running
              ? checking
                ? 'Comparing with the Freshdesk help centre (nothing is changed)…'
                : 'Pulling articles from the Freshdesk help centre…'
              : last?.finishedAt
                ? `Last ${last.dryRun ? 'check' : 'sync'} ${timeAgo(last.finishedAt)}: ${last.status === 'failed' ? 'failed' : countText(last)}`
                : 'Pull new and changed articles from the Freshdesk help centre.'}
          </p>
        </div>
        <div className="flex shrink-0 gap-2">
          <button type="button" className={buttonSecondary} onClick={() => void begin(true)} disabled={busy}>
            <SearchCheck className="h-4 w-4" aria-hidden />
            Check for updates
          </button>
          <button type="button" className={buttonPrimary} onClick={() => void begin(false)} disabled={busy}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden /> : <RefreshCw className="h-4 w-4" aria-hidden />}
            {busy ? (checking ? 'Checking…' : 'Syncing…') : pending > 0 ? `Sync now (${pending})` : 'Sync now'}
          </button>
        </div>
      </div>

      <div aria-live="polite">
        {running && job && (
          <div className="mt-3">
            <p className="text-xs font-medium text-slate-600">{job.message}</p>
            {percent !== null && (
              <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
                <div className="h-full rounded-full bg-[#1976D2] transition-all" style={{ width: `${percent}%` }} />
              </div>
            )}
          </div>
        )}

        {error && (
          <p className="mt-3 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            <span>
              {error} {/not running|not configured/i.test(error) && <>Start it with <code className="font-mono">python -m kb.cli serve-api</code>.</>}
            </span>
          </p>
        )}

        {!running && last && (
          <>
            {last.status === 'failed' ? (
              <p className="mt-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
                <span>{last.errors?.[0] ?? 'The sync failed. Nothing was changed.'}</span>
              </p>
            ) : last.dryRun ? (
              <p className="mt-3 text-xs text-slate-600">
                {pending > 0 ? (
                  <>
                    <span className="font-semibold text-slate-900">{pending} change{pending === 1 ? '' : 's'} available</span> on Freshdesk ({countText(last)}). Click <span className="font-semibold">Sync now</span> to apply them.
                  </>
                ) : (
                  'Everything is up to date with Freshdesk.'
                )}
              </p>
            ) : (
              <p className="mt-3 flex items-start gap-2 text-xs text-slate-600">
                <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" aria-hidden />
                <span>
                  {changeTotal(last) > 0 ? `Synced ${countText(last)}. Search results include the changes.` : 'Already up to date. Nothing to change.'}
                  {last.index?.status === 'failed' && ' The search index could not be updated; run the sync again.'}
                </span>
              </p>
            )}
            {last.status !== 'failed' && (last.errors?.length ?? 0) > 0 && (
              <p className="mt-2 text-xs text-amber-700">
                {last.errors!.length} warning{last.errors!.length === 1 ? '' : 's'}: {last.errors![0]}
              </p>
            )}
            {(last.changes?.length ?? 0) > 0 && (
              <details className="mt-2 text-xs">
                <summary className="cursor-pointer font-semibold text-[#1976D2]">Show {last.changes!.length} changed article{last.changes!.length === 1 ? '' : 's'}</summary>
                <ul className="mt-2 max-h-56 space-y-1 overflow-y-auto pr-2">
                  {last.changes!.map((c) => (
                    <li key={`${c.kind}-${c.articleId}`} className="flex gap-2">
                      <span className="w-16 shrink-0 font-semibold text-slate-500">{KIND_LABEL[c.kind]}</span>
                      <span className="min-w-0 truncate text-slate-700">{c.title}</span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
    </section>
  );
}
