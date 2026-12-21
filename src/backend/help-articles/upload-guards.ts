import 'server-only';
import type { UploadError } from '@/types/help-articles';
import { getHelpArticleActor, type HelpArticleActor } from './authorization';
import { KbServiceError, UPLOAD_ID_RE } from './kb-service';
import { isSameOriginRequest } from './request-guards';

export const NO_STORE = { 'Cache-Control': 'no-store' };

export function uploadError(status: number, code: string, message: string, article: UploadError['article'] = null): Response {
  const body: UploadError = { ok: false, code, message, article };
  return Response.json(body, { status, headers: NO_STORE });
}

/** Maps a KB service failure to a response; its messages are written for users. */
export function uploadServiceError(error: unknown): Response {
  if (error instanceof KbServiceError) {
    if (error.code) return uploadError(error.status, error.code, error.message, error.article);
    if (error.unavailable) return uploadError(503, 'SERVICE_UNAVAILABLE', error.message);
    if (error.status === 404) return uploadError(404, 'NOT_FOUND', 'This upload no longer exists. Upload the file again.');
    return uploadError(502, 'UPSTREAM_ERROR', 'The knowledge-base service could not process the request. Try again.');
  }
  return uploadError(500, 'UPSTREAM_ERROR', 'The upload failed unexpectedly. Try again.');
}

type Guard = { ok: true; actor: HelpArticleActor } | { ok: false; response: Response };

/** Session, role, upload id and (for changes) same-origin checks. */
export async function guardUpload(request: Request, options: { id?: string } = {}): Promise<Guard> {
  if (request.method !== 'GET' && !isSameOriginRequest(request)) {
    return { ok: false, response: uploadError(403, 'FORBIDDEN', 'Cross-site request refused.') };
  }
  const actor = await getHelpArticleActor();
  if (!actor) return { ok: false, response: uploadError(401, 'UNAUTHENTICATED', 'Sign in to continue.') };
  if (!actor.canEdit) return { ok: false, response: uploadError(403, 'FORBIDDEN', 'You are not allowed to upload help articles.') };
  if (options.id !== undefined && !UPLOAD_ID_RE.test(options.id)) {
    return { ok: false, response: uploadError(404, 'NOT_FOUND', 'This upload no longer exists. Upload the file again.') };
  }
  return { ok: true, actor };
}
