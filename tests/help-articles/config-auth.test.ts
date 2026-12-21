import { describe, expect, it } from 'vitest';
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { jwtVerify } from 'jose';
import { loadHelpArticlesConfig, writeDisabledReason, isGitHubConfigured } from '@/backend/help-articles/config';
import { toActor } from '@/backend/help-articles/authorization';
import { createTokenProvider } from '@/backend/help-articles/github-auth';

const base = {
  HELP_ARTICLES_GITHUB_OWNER: 'pravin157',
  HELP_ARTICLES_GITHUB_REPO: 'Project_IA',
} as Record<string, string>;
const load = (env: Record<string, string>) => loadHelpArticlesConfig({ ...base, ...env } as NodeJS.ProcessEnv);

describe('configuration', () => {
  it('defaults to writes enabled, main and content/help-articles, but needs GitHub credentials', () => {
    const config = load({ NODE_ENV: 'development' });
    expect(config).toMatchObject({ writesEnabled: true, baseBranch: 'main', contentRoot: 'content/help-articles', credentials: null });
    expect(writeDisabledReason(config)).toMatch(/GitHub credentials are not configured/);
  });

  it('turns submissions off for any HELP_ARTICLES_WRITES_ENABLED value other than true or blank', () => {
    const ready = { NODE_ENV: 'development', GITHUB_CONTENT_TOKEN: 't' };
    for (const value of ['', ' ', 'true', ' TRUE ']) {
      expect(writeDisabledReason(load({ ...ready, HELP_ARTICLES_WRITES_ENABLED: value })), `"${value}"`).toBeNull();
    }
    for (const value of ['false', 'FALSE', '0', 'off', 'ture']) {
      expect(writeDisabledReason(load({ ...ready, HELP_ARTICLES_WRITES_ENABLED: value })), `"${value}"`).toMatch(/turned off/);
    }
  });

  it('ignores the personal-access-token fallback in production', () => {
    expect(load({ NODE_ENV: 'development', GITHUB_CONTENT_TOKEN: 't' }).credentials).toEqual({ kind: 'token', token: 't' });
    const prod = load({ NODE_ENV: 'production', GITHUB_CONTENT_TOKEN: 't', HELP_ARTICLES_WRITES_ENABLED: 'true' });
    expect(prod.credentials).toBeNull();
    expect(writeDisabledReason(prod)).toMatch(/GITHUB_CONTENT_TOKEN is ignored in production/);
  });

  it('accepts GitHub App credentials with escaped newlines', () => {
    const config = load({ NODE_ENV: 'production', GITHUB_APP_ID: '1', GITHUB_APP_INSTALLATION_ID: '2', GITHUB_APP_PRIVATE_KEY: '-----BEGIN KEY-----\\nabc\\n-----END KEY-----', HELP_ARTICLES_WRITES_ENABLED: 'true' });
    expect(config.credentials).toMatchObject({ kind: 'app', privateKey: '-----BEGIN KEY-----\nabc\n-----END KEY-----' });
    expect(isGitHubConfigured(config)).toBe(true);
    expect(writeDisabledReason(config)).toBeNull();
  });

  it('rejects unsafe content roots, owners and branches', () => {
    for (const root of ['../secrets', '/etc', 'C:/vault', 'content/../..', '.git', 'content\\help']) {
      const config = load({ HELP_ARTICLES_CONTENT_ROOT: root });
      expect(config.contentRoot).toBe('content/help-articles');
      expect(config.configErrors.join()).toMatch(/CONTENT_ROOT/);
    }
    expect(load({ HELP_ARTICLES_GITHUB_OWNER: 'a/b' }).configErrors.join()).toMatch(/OWNER/);
    expect(load({ HELP_ARTICLES_BASE_BRANCH: 'main..x' }).configErrors.join()).toMatch(/BASE_BRANCH/);
  });

  it('lets every signed-in user edit, whatever their role, and nobody else', () => {
    expect(toActor({ sub: '42', email: 'writer@intoaec.ai', role: 'user' })).toMatchObject({ id: '42', canEdit: true });
    expect(toActor({ sub: '7', email: 'sales@intoaec.ai', role: 'admin' })).toMatchObject({ id: '7', canEdit: true });
    expect(toActor(null)).toBeNull();
    expect(toActor({ sub: '', email: 'writer@intoaec.ai', role: 'user' })).toBeNull();
  });
});

describe('GitHub App authentication', () => {
  it('mints an RS256 app JWT, requests a repo-scoped token with minimal permissions and caches it', async () => {
    const { privateKey, publicKey } = crypto.generateKeyPairSync('rsa', { modulusLength: 2048 });
    const pem = privateKey.export({ type: 'pkcs1', format: 'pem' }).toString();
    const calls: Array<{ url: string; init: RequestInit }> = [];
    let now = Date.UTC(2026, 0, 1);
    const provider = createTokenProvider({ kind: 'app', appId: '123', installationId: '456', privateKey: pem }, 'Project_IA', {
      now: () => now,
      fetch: async (url, init) => {
        calls.push({ url, init });
        return Response.json({ token: `inst-${calls.length}`, expires_at: new Date(now + 60 * 60_000).toISOString() }, { status: 201 });
      },
    });

    expect(await provider()).toBe('inst-1');
    expect(await provider()).toBe('inst-1');
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('https://api.github.com/app/installations/456/access_tokens');
    expect(JSON.parse(String(calls[0].init.body))).toEqual({
      repositories: ['Project_IA'],
      permissions: { contents: 'write', pull_requests: 'write', metadata: 'read' },
    });
    const jwt = String(new Headers(calls[0].init.headers).get('authorization')).replace('Bearer ', '');
    const { payload, protectedHeader } = await jwtVerify(jwt, publicKey, { currentDate: new Date(now) });
    expect(protectedHeader.alg).toBe('RS256');
    expect(payload.iss).toBe('123');

    now += 56 * 60_000; // within 5 minutes of expiry → refresh
    expect(await provider()).toBe('inst-2');
  });

  it('reports a clear error for an unreadable private key', async () => {
    const provider = createTokenProvider({ kind: 'app', appId: '1', installationId: '2', privateKey: 'not a key' }, 'r', { fetch: async () => new Response() });
    await expect(provider()).rejects.toThrow(/could not be read/);
  });
});

describe('client/server boundaries', () => {
  const srcRoot = path.resolve('src');
  const files: string[] = [];
  (function walk(dir: string) {
    for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, e.name);
      if (e.isDirectory()) walk(p);
      else if (/\.(ts|tsx)$/.test(e.name)) files.push(p);
    }
  })(srcRoot);
  const featureFiles = files.filter((f) => /help-articles/.test(f) || f.endsWith(path.join('dashboard', 'layout.tsx')));

  it('client components never import server-only code', () => {
    for (const file of featureFiles) {
      const text = fs.readFileSync(file, 'utf8');
      if (!/^['"]use client['"]/m.test(text)) continue;
      expect(text, file).not.toMatch(/from '@\/backend\//);
      expect(text, file).not.toMatch(/from 'node:/);
    }
  });

  it('every backend help-article module is marked server-only and no secrets use NEXT_PUBLIC_', () => {
    for (const file of featureFiles) {
      const text = fs.readFileSync(file, 'utf8');
      expect(text, file).not.toMatch(/env\.NEXT_PUBLIC_\w*/);
      if (file.includes(path.join('backend', 'help-articles'))) expect(text, file).toMatch(/^import 'server-only';/m);
    }
  });
});
