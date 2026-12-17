import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { NextRequest } from 'next/server';
import { getDemoUser, isDemoAuthEnabled, isDemoSession, safeDemoRedirect } from '@/backend/auth/demo-auth';

describe('demo login bypass gate', () => {
  it('is off unless explicitly enabled', () => {
    expect(isDemoAuthEnabled({ NODE_ENV: 'development' })).toBe(false);
    expect(isDemoAuthEnabled({ NODE_ENV: 'development', DEMO_AUTH_BYPASS: 'false' })).toBe(false);
    expect(isDemoAuthEnabled({ NODE_ENV: 'development', DEMO_AUTH_BYPASS: '1' })).toBe(false);
    expect(isDemoAuthEnabled({ NODE_ENV: 'development', DEMO_AUTH_BYPASS: 'true' })).toBe(true);
  });

  it('can never be enabled in production', () => {
    expect(isDemoAuthEnabled({ NODE_ENV: 'production', DEMO_AUTH_BYPASS: 'true' })).toBe(false);
  });

  it('recognises only the configured demo user as a demo session', () => {
    const env = { NODE_ENV: 'development', DEMO_AUTH_BYPASS: 'true', DEMO_AUTH_EMAIL: 'Demo@Example.test' };
    const demo = getDemoUser(env);
    expect(demo.email).toBe('demo@example.test');
    expect(isDemoSession({ sub: demo.id, email: demo.email }, env)).toBe(true);
    expect(isDemoSession({ sub: '7', email: 'someone@example.test' }, env)).toBe(false);
    expect(isDemoSession({ sub: demo.id, email: demo.email }, { ...env, NODE_ENV: 'production' })).toBe(false);
  });

  it('only redirects to dashboard paths after demo login', () => {
    expect(safeDemoRedirect('/dashboard/help-articles?q=x')).toBe('/dashboard/help-articles?q=x');
    expect(safeDemoRedirect('https://evil.example')).toBe('/dashboard');
    expect(safeDemoRedirect('//evil.example/dashboard')).toBe('/dashboard');
    expect(safeDemoRedirect('/login')).toBe('/dashboard');
    expect(safeDemoRedirect(null)).toBe('/dashboard');
  });
});

describe('GET /api/auth/demo-login', () => {
  beforeEach(() => {
    vi.resetModules();
    vi.spyOn(console, 'warn').mockImplementation(() => {});
  });
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  const call = async (path = '/api/auth/demo-login?next=/dashboard/help-articles') => {
    const { GET } = await import('@/app/api/auth/demo-login/route');
    return GET(new NextRequest(`http://localhost:3000${path}`));
  };

  it('returns 404 when the bypass is off', async () => {
    vi.stubEnv('NODE_ENV', 'development');
    vi.stubEnv('DEMO_AUTH_BYPASS', 'false');
    vi.stubEnv('JWT_SECRET', 'test-secret');
    const res = await call();
    expect(res.status).toBe(404);
    expect(res.cookies.get('access_token')).toBeUndefined();
  });

  it('returns 404 in production even when the flag is set', async () => {
    vi.stubEnv('NODE_ENV', 'production');
    vi.stubEnv('DEMO_AUTH_BYPASS', 'true');
    vi.stubEnv('JWT_SECRET', 'test-secret');
    const res = await call();
    expect(res.status).toBe(404);
    expect(res.cookies.get('access_token')).toBeUndefined();
  });

  it('signs in the demo user with a token the portal accepts', async () => {
    vi.stubEnv('NODE_ENV', 'development');
    vi.stubEnv('DEMO_AUTH_BYPASS', 'true');
    vi.stubEnv('JWT_SECRET', 'test-secret');
    vi.stubEnv('DEMO_AUTH_EMAIL', 'demo@example.test');
    const res = await call();
    expect(res.status).toBe(307);
    expect(res.headers.get('location')).toBe('http://localhost:3000/dashboard/help-articles');
    const token = res.cookies.get('access_token')?.value;
    expect(token).toBeTruthy();
    const { verifyAccessToken } = await import('@/backend/auth/tokens');
    const payload = await verifyAccessToken(token!);
    expect(payload?.email).toBe('demo@example.test');
  });
});
