import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { invalidateHelpCorpus } from '@/backend/help-articles/content-repository';
import { KbServiceError, kbStartSync, kbSyncStatus } from '@/backend/help-articles/kb-service';
import { isSameOriginRequest, jsonError, readJsonBody } from '@/backend/help-articles/request-guards';
import type { KbSyncState } from '@/types/help-articles';

const NO_STORE = { 'Cache-Control': 'no-store' };

// Id of the last finished sync whose results this server process has loaded.
let lastAppliedSyncId: string | null = null;

/** After a sync that changed files, make the site re-read the content folder once. */
function applyFinishedSync(state: KbSyncState) {
  const last = state.last;
  if (!last?.id || last.dryRun || last.id === lastAppliedSyncId) return;
  lastAppliedSyncId = last.id;
  invalidateHelpCorpus();
}

function serviceError(error: unknown): Response {
  if (error instanceof KbServiceError) {
    return jsonError(error.unavailable ? 503 : 502, 'UPSTREAM_ERROR', error.message, { retryable: true }, NO_STORE);
  }
  return jsonError(500, 'UPSTREAM_ERROR', 'Sync failed unexpectedly.', {}, NO_STORE);
}

async function requireEditor(): Promise<Response | null> {
  const actor = await getHelpArticleActor();
  if (!actor) return jsonError(401, 'UNAUTHENTICATED', 'Sign in to continue.', {}, NO_STORE);
  if (!actor.canEdit) return jsonError(403, 'FORBIDDEN', 'Only help-article editors can sync from Freshdesk.', {}, NO_STORE);
  return null;
}

/** GET /api/admin/help-articles/sync: progress of the running sync, or the last result. */
export async function GET() {
  const denied = await requireEditor();
  if (denied) return denied;
  try {
    const state = await kbSyncStatus();
    applyFinishedSync(state);
    return Response.json(state, { headers: NO_STORE });
  } catch (error) {
    return serviceError(error);
  }
}

/**
 * POST /api/admin/help-articles/sync  { "dryRun"?: boolean }
 * Starts pulling new and changed articles from the public Freshdesk portal, then
 * re-indexes them for search. 202 when started, 409 when a sync is already running.
 */
export async function POST(request: Request) {
  if (!isSameOriginRequest(request)) return jsonError(403, 'FORBIDDEN', 'Cross-site request refused.', {}, NO_STORE);
  const denied = await requireEditor();
  if (denied) return denied;
  const body = await readJsonBody(request, 1024);
  if (!body.ok) return body.response;
  const dryRun = typeof body.value === 'object' && body.value !== null && (body.value as { dryRun?: unknown }).dryRun === true;
  try {
    const { started, state } = await kbStartSync(dryRun);
    return Response.json(state, { status: started ? 202 : 409, headers: NO_STORE });
  } catch (error) {
    return serviceError(error);
  }
}
