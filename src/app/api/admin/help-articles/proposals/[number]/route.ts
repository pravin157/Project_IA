import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { createDefaultDeps, getProposalStatus } from '@/backend/help-articles/proposal-service';
import { jsonError } from '@/backend/help-articles/request-guards';

/** GET /api/admin/help-articles/proposals/:number — live status of a portal-created pull request. */
export async function GET(_request: Request, ctx: { params: Promise<{ number: string }> }) {
  const actor = await getHelpArticleActor();
  if (!actor) return jsonError(401, 'UNAUTHENTICATED', 'Please sign in again.');
  if (!actor.canEdit) return jsonError(403, 'FORBIDDEN', 'You are not allowed to view proposals.');

  const { number } = await ctx.params;
  const parsed = /^\d{1,10}$/.test(number) ? Number(number) : NaN;
  const result = await getProposalStatus(parsed, await createDefaultDeps());
  return Response.json(result.body, { status: result.status, headers: { 'Cache-Control': 'no-store' } });
}
