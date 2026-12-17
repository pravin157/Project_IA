import 'server-only';
import { getSessionUser, type AccessTokenPayload } from '@/backend/auth/tokens';
import { getHelpArticlesConfig, type HelpArticlesConfig } from './config';

export interface HelpArticleActor {
  id: string;
  email: string;
  role: string;
  canEdit: boolean;
}

/**
 * Reading is open to any authenticated portal user (sign-up is restricted to
 * company addresses). Editing requires the user's verified session email to be
 * on the server-side HELP_ARTICLES_EDITOR_EMAILS allowlist; default deny.
 * Roles from the browser are never trusted; the allowlist is not derived from
 * the `role` claim so newly registered users never gain edit rights.
 */
export function canEditHelpArticles(user: Pick<AccessTokenPayload, 'email'> | null, config: HelpArticlesConfig): boolean {
  if (!user || typeof user.email !== 'string') return false;
  const email = user.email.trim().toLowerCase();
  return email.length > 0 && config.editorEmails.has(email);
}

export function toActor(user: AccessTokenPayload | null, config: HelpArticlesConfig): HelpArticleActor | null {
  if (!user || typeof user.sub !== 'string' || !user.sub) return null;
  return {
    id: user.sub,
    email: typeof user.email === 'string' ? user.email : '',
    role: typeof user.role === 'string' ? user.role : 'user',
    canEdit: canEditHelpArticles(user, config),
  };
}

/** Current actor from the verified access_token cookie, or null when anonymous. */
export async function getHelpArticleActor(): Promise<HelpArticleActor | null> {
  const user = await getSessionUser();
  return toActor(user, getHelpArticlesConfig());
}
