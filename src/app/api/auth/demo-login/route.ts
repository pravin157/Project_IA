import { NextResponse, type NextRequest } from 'next/server';
import { SignJWT } from 'jose';
import { ACCESS_COOKIE_OPTIONS, ACCESS_TOKEN_COOKIE } from '@/backend/auth/tokens';
import {
  DEMO_SESSION_MAX_AGE,
  getDemoUser,
  isDemoAuthEnabled,
  safeDemoRedirect,
} from '@/backend/auth/demo-auth';

/**
 * GET /api/auth/demo-login?next=/dashboard/...
 *
 * Local demo only: signs the browser in as the demo user without the login
 * page. Returns 404 unless DEMO_AUTH_BYPASS=true and NODE_ENV !== 'production'.
 */
export async function GET(request: NextRequest) {
  if (!isDemoAuthEnabled()) {
    return NextResponse.json({ error: 'Not found' }, { status: 404 });
  }

  const secret = process.env.JWT_SECRET;
  if (!secret) {
    return NextResponse.json(
      { error: 'Demo login needs JWT_SECRET to be set (for example in .env.local).' },
      { status: 500 }
    );
  }

  const user = getDemoUser();
  const token = await new SignJWT({ sub: user.id, role: user.role, email: user.email })
    .setProtectedHeader({ alg: 'HS256' })
    .setIssuedAt()
    .setExpirationTime(`${DEMO_SESSION_MAX_AGE}s`)
    .setIssuer('project-ia')
    .setAudience('project-ia-api')
    .sign(new TextEncoder().encode(secret));

  console.warn(`[demo-auth] Login bypass used: signed in as ${user.email}. Never enable DEMO_AUTH_BYPASS outside local testing.`);

  const destination = safeDemoRedirect(request.nextUrl.searchParams.get('next'));
  const response = NextResponse.redirect(new URL(destination, request.url));
  response.cookies.set(ACCESS_TOKEN_COOKIE, token, { ...ACCESS_COOKIE_OPTIONS, maxAge: DEMO_SESSION_MAX_AGE });
  response.headers.set('Cache-Control', 'no-store');
  return response;
}
