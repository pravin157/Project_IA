import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// Session is controlled directly; authorization, guards and the KB client are real.
// The Python service is replaced by a stubbed global fetch.
const session = vi.hoisted(() => ({ user: null as null | { sub: string; email: string; role: string } }));
vi.mock('@/backend/auth/tokens', () => ({ getSessionUser: async () => session.user }));

const ORIGIN = 'http://localhost:3000';
const TOKEN = 'x'.repeat(32);
const editor = { sub: '42', email: 'editor@intoaec.ai', role: 'user' };
const reader = { sub: '7', email: 'reader@intoaec.ai', role: 'admin' };
const savedEnv = { ...process.env };
const KEY = `ab/${'c'.repeat(64)}.png`;

type Handler = (request: Request, ctx: { params: Promise<Record<string, string | string[]>> }) => Promise<Response>;
let syncGET: () => Promise<Response>;
let syncPOST: (request: Request) => Promise<Response>;
let imageGET: Handler;
let loadKbServiceConfig: typeof import('@/backend/help-articles/kb-service').loadKbServiceConfig;

const calls: Array<{ url: string; init?: RequestInit }> = [];
let upstream: (url: string, init?: RequestInit) => Response = () => Response.json({ running: false, job: null, last: null });

beforeAll(async () => {
  Object.assign(process.env, {
    HELP_ARTICLES_EDITOR_EMAILS: 'editor@intoaec.ai',
    KB_SERVICE_URL: 'http://127.0.0.1:8765',
    KB_SERVICE_TOKEN: TOKEN,
  });
  const sync = await import('@/app/api/admin/help-articles/sync/route');
  syncGET = sync.GET;
  syncPOST = sync.POST;
  imageGET = (await import('@/app/api/admin/help-articles/kb-images/[...key]/route')).GET as unknown as Handler;
  ({ loadKbServiceConfig } = await import('@/backend/help-articles/kb-service'));
}, 60_000);

afterAll(() => {
  process.env = savedEnv;
});

beforeEach(() => {
  session.user = null;
  calls.length = 0;
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return upstream(String(url), init);
  });
});

afterEach(() => {
  vi.unstubAllGlobals();
  upstream = () => Response.json({ running: false, job: null, last: null });
});

const post = (body: unknown, headers: Record<string, string> = {}) =>
  new Request(`${ORIGIN}/api/admin/help-articles/sync`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', origin: ORIGIN, ...headers },
    body: JSON.stringify(body),
  });

describe('KB service config', () => {
  it('accepts only loopback http URLs and a long enough token', () => {
    expect(loadKbServiceConfig({ KB_SERVICE_TOKEN: TOKEN } as unknown as NodeJS.ProcessEnv)).toEqual({ url: 'http://127.0.0.1:8765', token: TOKEN });
    expect(loadKbServiceConfig({ KB_SERVICE_TOKEN: 'short' } as unknown as NodeJS.ProcessEnv)).toBeNull();
    for (const url of ['http://example.com:8765', 'https://127.0.0.1:8765', 'http://127.0.0.1:8765/api', 'not a url']) {
      expect(loadKbServiceConfig({ KB_SERVICE_TOKEN: TOKEN, KB_SERVICE_URL: url } as unknown as NodeJS.ProcessEnv)).toBeNull();
    }
  });
});

describe('Freshdesk sync endpoint', () => {
  it('requires a signed-in editor', async () => {
    expect((await syncGET()).status).toBe(401);
    session.user = reader;
    expect((await syncGET()).status).toBe(403);
    expect((await syncPOST(post({}))).status).toBe(403);
    expect(calls).toHaveLength(0);
  });

  it('refuses cross-site POSTs before doing anything', async () => {
    session.user = editor;
    const response = await syncPOST(post({}, { origin: 'https://evil.example' }));
    expect(response.status).toBe(403);
    expect(calls).toHaveLength(0);
  });

  it('starts a sync with the shared token and never returns it', async () => {
    session.user = editor;
    upstream = () => Response.json({ running: true, job: { id: '1', phase: 'listing', message: 'x', dryRun: true, startedAt: 1 }, last: null }, { status: 202 });
    const response = await syncPOST(post({ dryRun: true }));
    expect(response.status).toBe(202);
    expect(calls[0].url).toBe('http://127.0.0.1:8765/sync');
    expect((calls[0].init?.headers as Record<string, string>)['X-KB-Token']).toBe(TOKEN);
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({ dry_run: true });
    expect(await response.text()).not.toContain(TOKEN);
  });

  it('passes through "already running" as 409', async () => {
    session.user = editor;
    upstream = () => Response.json({ running: true, job: null, last: null }, { status: 409 });
    expect((await syncPOST(post({}))).status).toBe(409);
  });

  it('reports a stopped service as 503 with a readable message', async () => {
    session.user = editor;
    upstream = () => {
      throw new TypeError('fetch failed');
    };
    const response = await syncGET();
    expect(response.status).toBe(503);
    expect((await response.json()).message).toMatch(/not running/);
  });
});

describe('KB image proxy', () => {
  it('requires a session and a valid content-addressed key', async () => {
    const ctx = (key: string[]) => ({ params: Promise.resolve({ key }) });
    expect((await imageGET(new Request(`${ORIGIN}/x`), ctx(KEY.split('/')))).status).toBe(401);
    session.user = reader;
    for (const bad of [['..', '..', '.env.kb'], ['ab', 'notahash.png'], ['ab', `${'c'.repeat(64)}.svg`]]) {
      expect((await imageGET(new Request(`${ORIGIN}/x`), ctx(bad))).status).toBe(404);
    }
    expect(calls).toHaveLength(0);
  });

  it('streams the stored screenshot with immutable caching', async () => {
    session.user = reader;
    upstream = () => new Response(new Uint8Array([137, 80, 78, 71]), { status: 200 });
    const response = await imageGET(new Request(`${ORIGIN}/x`), { params: Promise.resolve({ key: KEY.split('/') }) });
    expect(response.status).toBe(200);
    expect(response.headers.get('content-type')).toBe('image/png');
    expect(response.headers.get('cache-control')).toContain('immutable');
    expect(calls[0].url).toBe(`http://127.0.0.1:8765/images/${KEY}`);
  });
});
