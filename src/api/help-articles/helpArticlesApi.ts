// Browser client for the protected help-article endpoints. Uses fetch (not the
// shared axios client) because the editor needs exact status codes and bodies.
import type { ArticleRevision, KbSyncState, ProposalError, ProposalRequest, ProposalResponse, ProposalStatus } from '@/types/help-articles';

const BASE = '/api/admin/help-articles';

export type ApiResult<T> = { ok: true; status: number; data: T } | { ok: false; status: number; error: ProposalError };

/** Fetch that refreshes the 15-minute access token once on 401 (existing auth flow). */
export async function fetchWithRefresh(input: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(input, { credentials: 'same-origin', cache: 'no-store', ...init });
  if (response.status !== 401) return response;
  const refreshed = await fetch('/api/auth/refresh', { method: 'POST', credentials: 'same-origin' }).catch(() => null);
  if (!refreshed?.ok) return response;
  return fetch(input, { credentials: 'same-origin', cache: 'no-store', ...init });
}

async function toResult<T>(response: Response): Promise<ApiResult<T>> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    body = null;
  }
  if (response.ok && body && typeof body === 'object') return { ok: true, status: response.status, data: body as T };
  const error: ProposalError =
    body && typeof body === 'object' && 'code' in body
      ? (body as ProposalError)
      : { ok: false, code: response.status === 401 ? 'UNAUTHENTICATED' : 'UPSTREAM_ERROR', message: `Request failed (${response.status}).`, retryable: response.status >= 500 };
  return { ok: false, status: response.status, error };
}

function networkError(): ApiResult<never> {
  return { ok: false, status: 0, error: { ok: false, code: 'UPSTREAM_ERROR', message: 'Network error. Check your connection and try again.', retryable: true } };
}

export async function fetchArticleRevision(articleId: string): Promise<ApiResult<ArticleRevision>> {
  try {
    return await toResult<ArticleRevision>(await fetchWithRefresh(`${BASE}/articles/${encodeURIComponent(articleId)}`));
  } catch {
    return networkError();
  }
}

export async function submitArticleProposal(request: ProposalRequest): Promise<ApiResult<Extract<ProposalResponse, { ok: true }>>> {
  try {
    const response = await fetchWithRefresh(`${BASE}/proposals`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(request),
    });
    return await toResult(response);
  } catch {
    return networkError();
  }
}

export async function fetchProposalStatus(number: number): Promise<ApiResult<ProposalStatus>> {
  try {
    return await toResult<ProposalStatus>(await fetchWithRefresh(`${BASE}/proposals/${number}`));
  } catch {
    return networkError();
  }
}

export async function fetchHelpArticlePermissions(): Promise<{ canEdit: boolean }> {
  try {
    const response = await fetch(`${BASE}/session`, { credentials: 'same-origin', cache: 'no-store' });
    if (!response.ok) return { canEdit: false };
    const body = (await response.json()) as { canEdit?: unknown };
    return { canEdit: body.canEdit === true };
  } catch {
    return { canEdit: false };
  }
}

/** State of the Freshdesk sync (running job or last result). Editors only. */
export async function fetchSyncState(): Promise<ApiResult<KbSyncState>> {
  try {
    return await toResult<KbSyncState>(await fetchWithRefresh(`${BASE}/sync`));
  } catch {
    return networkError();
  }
}

/** Start a Freshdesk sync; `dryRun` only checks what would change. Status 409 = already running. */
export async function startSync(dryRun: boolean): Promise<ApiResult<KbSyncState>> {
  try {
    const response = await fetchWithRefresh(`${BASE}/sync`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ dryRun }),
    });
    if (response.status === 409) {
      // Already running: the body is the current state, which the caller keeps polling.
      const state = (await response.json().catch(() => null)) as KbSyncState | null;
      if (state && typeof state === 'object' && 'running' in state) return { ok: true, status: 409, data: state };
    }
    return await toResult<KbSyncState>(response);
  } catch {
    return networkError();
  }
}
