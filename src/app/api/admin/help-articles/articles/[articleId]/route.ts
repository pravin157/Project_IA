import { logHelpArticleEvent } from '@/backend/help-articles/audit-log';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { invalidateHelpCorpus } from '@/backend/help-articles/content-repository';
import { kbDeleteArticle } from '@/backend/help-articles/kb-service';
import { createDefaultDeps, getEditorRevision } from '@/backend/help-articles/proposal-service';
import { jsonError } from '@/backend/help-articles/request-guards';
import { NO_STORE, guardUpload, uploadError, uploadServiceError } from '@/backend/help-articles/upload-guards';
import { UPLOADED_ARTICLE_ID_RE } from '@/shared/help-articles/upload';

/**
 * GET /api/admin/help-articles/articles/:articleId
 * Editor-only: latest revision of the article on the configured base branch
 * (Markdown, blob sha and base commit sha), or the deployed snapshot when
 * GitHub is unavailable (submission is then disabled with a reason).
 */
export async function GET(_request: Request, ctx: { params: Promise<{ articleId: string }> }) {
  const actor = await getHelpArticleActor();
  if (!actor) return jsonError(401, 'UNAUTHENTICATED', 'Please sign in again.');
  if (!actor.canEdit) return jsonError(403, 'FORBIDDEN', 'You are not allowed to edit help articles.');

  const { articleId } = await ctx.params;
  const result = await getEditorRevision(articleId, await createDefaultDeps());
  return Response.json(result.body, { status: result.status, headers: { 'Cache-Control': 'no-store' } });
}

/** DELETE: removes an article that was uploaded in the portal. Freshdesk articles are refused. */
export async function DELETE(request: Request, ctx: { params: Promise<{ articleId: string }> }) {
  const guard = await guardUpload(request);
  if (!guard.ok) return guard.response;
  const { articleId } = await ctx.params;
  if (!UPLOADED_ARTICLE_ID_RE.test(articleId)) return uploadError(403, 'NOT_AN_UPLOAD', 'Only uploaded articles can be deleted here.');
  try {
    await kbDeleteArticle(articleId);
    invalidateHelpCorpus();
    logHelpArticleEvent({ event: 'upload_deleted', actorId: guard.actor.id, actorEmail: guard.actor.email, articleId });
    return Response.json({ ok: true }, { headers: NO_STORE });
  } catch (error) {
    return uploadServiceError(error);
  }
}
