import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { createDefaultDeps, submitProposal } from '@/backend/help-articles/proposal-service';
import { isSameOriginRequest, jsonError, readJsonBody } from '@/backend/help-articles/request-guards';
import { rateLimit } from '@/backend/security/rate-limit';

/**
 * POST /api/admin/help-articles/proposals
 * Editor-only: commits one edited article to a new review branch and opens a
 * pull request into the configured base branch. Never merges or pushes to base.
 */
export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) return jsonError(403, 'FORBIDDEN', 'Cross-site requests are not allowed.');

  const actor = await getHelpArticleActor();
  if (!actor) return jsonError(401, 'UNAUTHENTICATED', 'Please sign in again.');
  if (!actor.canEdit) return jsonError(403, 'FORBIDDEN', 'You are not allowed to edit help articles.');

  // Per-instance limiter (see docs/help-articles.md); duplicate submissions are
  // additionally prevented by reconciling the request id against GitHub state.
  const limit = rateLimit(`help-articles:proposal:${actor.id}`, 10, 10 * 60_000);
  if (!limit.allowed) {
    return jsonError(429, 'RATE_LIMITED', 'Too many submissions. Please wait a few minutes.', {}, {
      'Retry-After': String(Math.ceil(limit.retryAfterMs / 1000)),
    });
  }

  const body = await readJsonBody(request);
  if (!body.ok) return body.response;

  const result = await submitProposal(body.value, actor, await createDefaultDeps());
  return Response.json(result.body, { status: result.status, headers: { 'Cache-Control': 'no-store' } });
}
