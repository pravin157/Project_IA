// Browser client for manual article uploads.
import type { ArticleUpload, UploadError } from '@/types/help-articles';
import { fetchWithRefresh } from './helpArticlesApi';

const BASE = '/api/admin/help-articles/uploads';

export type UploadResult<T> = { ok: true; data: T } | { ok: false; status: number; error: UploadError };

export function uploadImageUrl(uploadId: string, name: string): string {
  return `${BASE}/${uploadId}/images/${encodeURIComponent(name)}`;
}

function toError(status: number, body: unknown): UploadError {
  if (body && typeof body === 'object' && 'code' in body && 'message' in body) return body as UploadError;
  if (status === 0) return { ok: false, code: 'NETWORK', message: 'Network error. Check your connection and try again.' };
  if (status === 401) return { ok: false, code: 'UNAUTHENTICATED', message: 'Your session has expired. Sign in again.' };
  if (status === 413) return { ok: false, code: 'TOO_LARGE', message: 'The file is too large.' };
  return { ok: false, code: 'UPSTREAM_ERROR', message: `Request failed (${status}). Try again.` };
}

function parse(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

/** One attempt with XMLHttpRequest, because fetch cannot report upload progress. */
function send(file: File, onProgress: (fraction: number) => void, signal: AbortSignal): Promise<{ status: number; body: unknown }> {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', BASE);
    xhr.setRequestHeader('Content-Type', 'application/octet-stream');
    xhr.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(event.loaded / event.total);
    };
    xhr.upload.onload = () => onProgress(1);
    xhr.onload = () => resolve({ status: xhr.status, body: parse(xhr.responseText) });
    xhr.onerror = () => resolve({ status: 0, body: null });
    xhr.onabort = () => resolve({ status: 0, body: null });
    signal.addEventListener('abort', () => xhr.abort(), { once: true });
    if (signal.aborted) resolve({ status: 0, body: null });
    else xhr.send(file);
  });
}

/** Uploads a document and resolves with the extracted draft. */
export async function uploadArticleFile(file: File, onProgress: (fraction: number) => void, signal: AbortSignal): Promise<UploadResult<ArticleUpload>> {
  let response = await send(file, onProgress, signal);
  if (response.status === 401) {
    // Same one-time refresh of the short-lived access token as the other requests.
    const refreshed = await fetch('/api/auth/refresh', { method: 'POST', credentials: 'same-origin' }).catch(() => null);
    if (refreshed?.ok) response = await send(file, onProgress, signal);
  }
  if (response.status === 201 && response.body) return { ok: true, data: response.body as ArticleUpload };
  return { ok: false, status: response.status, error: toError(response.status, response.body) };
}

async function request<T>(path: string, init?: RequestInit, base = BASE): Promise<UploadResult<T>> {
  try {
    const response = await fetchWithRefresh(`${base}/${path}`, init);
    const body = parse(await response.text());
    if (response.ok && body) return { ok: true, data: body as T };
    return { ok: false, status: response.status, error: toError(response.status, body) };
  } catch {
    return { ok: false, status: 0, error: toError(0, null) };
  }
}

export const fetchUpload = (id: string) => request<ArticleUpload>(id);

/** An existing folder, or a new one inside an existing section. */
export type UploadDestination = { folderKey: string } | { newFolder: { groupKey: string; name: string } };

export const publishUpload = (id: string, title: string, destination: UploadDestination) =>
  request<ArticleUpload>(`${id}/publish`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title, ...destination }),
  });

/** Removes an uploaded article from the portal and its search. */
export const deleteUploadedArticle = (articleId: string) =>
  request<{ ok: true }>(encodeURIComponent(articleId), { method: 'DELETE' }, '/api/admin/help-articles/articles');

export const discardUpload = (id: string) => request<{ ok: true }>(id, { method: 'DELETE', keepalive: true });
