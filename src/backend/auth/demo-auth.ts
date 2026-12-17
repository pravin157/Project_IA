// Demo login bypass for local testing.
//
// Turned on ONLY when DEMO_AUTH_BYPASS=true AND NODE_ENV is not "production"
// (`next dev`). `next build`/`next start` and every Vercel deployment run with
// NODE_ENV=production, so the bypass can never be active there.
//
// No imports on purpose: this file is used by the edge proxy (middleware) too.

export const DEMO_LOGIN_PATH = '/api/auth/demo-login';

/** Demo sessions last a working day instead of 15 minutes. */
export const DEMO_SESSION_MAX_AGE = 12 * 60 * 60;

export interface DemoUser {
  id: string;
  email: string;
  role: string;
  name: string;
}

type Env = Record<string, string | undefined>;

export function isDemoAuthEnabled(env: Env = process.env): boolean {
  return env.NODE_ENV !== 'production' && env.DEMO_AUTH_BYPASS?.trim().toLowerCase() === 'true';
}

export function getDemoUser(env: Env = process.env): DemoUser {
  return {
    id: env.DEMO_AUTH_USER_ID?.trim() || '0',
    email: (env.DEMO_AUTH_EMAIL?.trim() || 'demo@intoaec.local').toLowerCase(),
    role: env.DEMO_AUTH_ROLE?.trim() || 'admin',
    name: env.DEMO_AUTH_NAME?.trim() || 'Demo User',
  };
}

export function isDemoSession(user: { sub?: string; email?: string } | null, env: Env = process.env): boolean {
  if (!user || !isDemoAuthEnabled(env)) return false;
  const demo = getDemoUser(env);
  return user.sub === demo.id && user.email?.toLowerCase() === demo.email;
}

/** Only same-site dashboard paths are allowed as the post-login destination. */
export function safeDemoRedirect(next: string | null | undefined): string {
  if (!next || !next.startsWith('/dashboard') || next.startsWith('//') || next.includes('\\')) return '/dashboard';
  return next;
}
