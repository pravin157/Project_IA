import 'server-only';
import type { ArticleUpload, KbSearchResponse, KbSyncState, UploadArticleRef } from '@/types/help-articles';

/**
 * Server-only client for the local Python knowledge-base service
 * (`python -m kb.cli serve-api`). It provides semantic search over the pgvector
 * index, the stored screenshots, the Freshdesk sync job and article uploads.
 *
 * KB_SERVICE_URL must point at a loopback address; KB_SERVICE_TOKEN is a shared
 * secret that is sent only to that service and never to the browser.
 */

export class KbServiceError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly unavailable = false,
    /** Machine-readable code and related article, set by the upload endpoints. */
    readonly code: string | null = null,
    readonly article: UploadArticleRef | null = null
  ) {
    super(message);
  }
}

const LOOPBACK = new Set(['127.0.0.1', 'localhost', '[::1]']);
export const KB_IMAGE_KEY_RE = /^[0-9a-f]{2}\/[0-9a-f]{64}\.(png|jpg|gif|webp)$/;

interface KbServiceConfig {
  url: string;
  token: string;
}

export function loadKbServiceConfig(env: NodeJS.ProcessEnv = process.env): KbServiceConfig | null {
  const token = env.KB_SERVICE_TOKEN?.trim() ?? '';
  const raw = (env.KB_SERVICE_URL?.trim() || 'http://127.0.0.1:8765').replace(/\/+$/, '');
  if (token.length < 24) return null;
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  if (url.protocol !== 'http:' || !LOOPBACK.has(url.hostname) || url.pathname !== '/') return null;
  return { url: url.origin, token };
}

async function call(path: string, init: RequestInit & { timeoutMs?: number } = {}): Promise<Response> {
  const config = loadKbServiceConfig();
  if (!config) throw new KbServiceError('Smart search is not configured on this server.', 503, true);
  const { timeoutMs = 8000, ...rest } = init;
  try {
    return await fetch(`${config.url}${path}`, {
      ...rest,
      cache: 'no-store',
      headers: { ...(rest.headers ?? {}), 'X-KB-Token': config.token },
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    throw new KbServiceError('The knowledge-base service is not running.', 503, true);
  }
}

async function json<T>(response: Response): Promise<T> {
  const body = (await response.json().catch(() => null)) as (T & { error?: string; code?: string; article?: UploadArticleRef | null }) | null;
  if (!response.ok && body?.code && body.error) {
    throw new KbServiceError(body.error, response.status, false, body.code, body.article ?? null);
  }
  if (!response.ok && response.status !== 409) {
    throw new KbServiceError(body?.error || `Knowledge-base service error (${response.status}).`, response.status);
  }
  if (!body) throw new KbServiceError('Invalid response from the knowledge-base service.', 502);
  return body;
}

export async function kbSearch(query: string, options: { topK?: number; category?: string | null } = {}): Promise<KbSearchResponse> {
  const response = await call('/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query: query.slice(0, 200), top_k: options.topK ?? 10, ...(options.category ? { category: options.category } : {}) }),
  });
  return json<KbSearchResponse>(response);
}

export async function kbSyncStatus(): Promise<KbSyncState> {
  return json<KbSyncState>(await call('/sync', { timeoutMs: 5000 }));
}

export async function kbStartSync(dryRun: boolean): Promise<{ started: boolean; state: KbSyncState }> {
  const response = await call('/sync', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ dry_run: dryRun }),
    timeoutMs: 5000,
  });
  const state = await json<KbSyncState>(response);
  return { started: response.status === 202, state };
}

/** Screenshot bytes for a validated storage key (`ab/<sha256>.<ext>`). */
export async function kbImage(key: string): Promise<Response> {
  if (!KB_IMAGE_KEY_RE.test(key)) throw new KbServiceError('Not found', 404);
  return call(`/images/${key}`, { timeoutMs: 10000 });
}

/* ───────────────────────── article uploads ───────────────────────── */

export const UPLOAD_ID_RE = /^[0-9a-f]{32}$/;
export const UPLOAD_IMAGE_RE = /^img-\d{3}\.(png|jpg|gif|webp)$/;

/** The service has no such endpoint: it was started before this feature was added. */
async function refuseOutdated(response: Response): Promise<void> {
  if (response.status !== 404) return;
  const body = (await response.clone().json().catch(() => null)) as { code?: string } | null;
  if (body?.code) return;
  throw new KbServiceError(
    'The running knowledge-base service is an older version without this feature. Stop it (it may be running from "npm run dev:all"), start it again and retry.',
    503,
    true,
    'SERVICE_OUTDATED'
  );
}

/** Sends a document for extraction and returns the draft shown in the preview. */
export async function kbCreateUpload(fileName: string, bytes: ArrayBuffer): Promise<ArticleUpload> {
  const response = await call('/uploads', {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream', 'X-File-Name': encodeURIComponent(fileName) },
    body: bytes,
    timeoutMs: 240_000,
  });
  await refuseOutdated(response);
  return json<ArticleUpload>(response);
}

export async function kbUpload(id: string): Promise<ArticleUpload> {
  return json<ArticleUpload>(await call(`/uploads/${id}`));
}

export async function kbPublishUpload(
  id: string,
  input: { title: string; folder: string[]; category: string; parentCategory: string; createFolder: boolean }
): Promise<ArticleUpload> {
  const response = await call(`/uploads/${id}/publish`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title: input.title, folder: input.folder, category: input.category, parent_category: input.parentCategory, create_folder: input.createFolder }),
  });
  return json<ArticleUpload>(response);
}

export async function kbDiscardUpload(id: string): Promise<void> {
  await json<{ ok: boolean }>(await call(`/uploads/${id}`, { method: 'DELETE' }));
}

/** Deletes a published upload. Its files are kept in the service's archive folder. */
export async function kbDeleteArticle(articleId: string): Promise<void> {
  const response = await call(`/articles/${articleId}`, { method: 'DELETE', timeoutMs: 30_000 });
  await refuseOutdated(response);
  await json<{ ok: boolean }>(response);
}

export async function kbUploadImage(id: string, name: string): Promise<Response> {
  return call(`/uploads/${id}/images/${name}`, { timeoutMs: 10000 });
}
