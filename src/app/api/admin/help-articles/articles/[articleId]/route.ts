import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { createDefaultDeps, getEditorRevision } from '@/backend/help-articles/proposal-service';
import { jsonError } from '@/backend/help-articles/request-guards';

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
