import { getHelpArticleActor } from '@/backend/help-articles/authorization';

/** GET /api/admin/help-articles/session — whether the current user may edit (for navigation only). */
export async function GET() {
  const actor = await getHelpArticleActor();
  if (!actor) return Response.json({ authenticated: false, canEdit: false }, { status: 401, headers: { 'Cache-Control': 'no-store' } });
  return Response.json({ authenticated: true, canEdit: actor.canEdit }, { headers: { 'Cache-Control': 'no-store' } });
}
