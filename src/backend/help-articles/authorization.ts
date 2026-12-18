import 'server-only';
import { getSessionUser, type AccessTokenPayload } from '@/backend/auth/tokens';

export interface HelpArticleActor {
  id: string;
  email: string;
  role: string;
  canEdit: boolean;
}

/**
 * Every signed-in portal user may read, edit and sync help articles; the role
 * does not matter. Edits still go through a reviewed GitHub pull request.
 * `canEdit` is the one switch the routes and pages check, so a narrower rule
 * can be put back here.
 */
export function toActor(user: AccessTokenPayload | null): HelpArticleActor | null {
  if (!user || typeof user.sub !== 'string' || !user.sub) return null;
  return {
    id: user.sub,
    email: typeof user.email === 'string' ? user.email : '',
    role: typeof user.role === 'string' ? user.role : 'user',
    canEdit: true,
  };
}

/** Current actor from the verified access_token cookie, or null when anonymous. */
export async function getHelpArticleActor(): Promise<HelpArticleActor | null> {
  return toActor(await getSessionUser());
}
