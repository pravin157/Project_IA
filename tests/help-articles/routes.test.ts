import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// Session comes from the verified access_token cookie in production; here we
// control it directly. Everything else (authorization, guards, services) is real.
const session = vi.hoisted(() => ({ user: null as null | { sub: string; email: string; role: string } }));
vi.mock('@/backend/auth/tokens', () => ({ getSessionUser: async () => session.user }));

const ORIGIN = 'http://localhost:3000';
const editor = { sub: '42', email: 'Editor@IntoAEC.ai', role: 'user' };
const salesUser = { sub: '7', email: 'sales@intoaec.ai', role: 'admin' };
const savedEnv = { ...process.env };

type Handler = (request: Request, ctx: { params: Promise<Record<string, string | string[]>> }) => Promise<Response>;
let revisionGET: Handler;
let proposalsPOST: (request: Request) => Promise<Response>;
let statusGET: Handler;
let sessionGET: () => Promise<Response>;
let assetGET: Handler;

beforeAll(async () => {
  Object.assign(process.env, {
    HELP_ARTICLES_EDITOR_EMAILS: 'editor@intoaec.ai, other@intoaec.ai',
    HELP_ARTICLES_WRITES_ENABLED: 'false',
    HELP_ARTICLES_CONTENT_ROOT: 'content/help-articles',
  });
  delete process.env.GITHUB_CONTENT_TOKEN;
  delete process.env.GITHUB_APP_ID;
  revisionGET = (await import('@/app/api/admin/help-articles/articles/[articleId]/route')).GET as unknown as Handler;
  proposalsPOST = (await import('@/app/api/admin/help-articles/proposals/route')).POST;
  statusGET = (await import('@/app/api/admin/help-articles/proposals/[number]/route')).GET as unknown as Handler;
  sessionGET = (await import('@/app/api/admin/help-articles/session/route')).GET;
  assetGET = (await import('@/app/api/admin/help-articles/assets/[...key]/route')).GET as unknown as Handler;
}, 60_000);

afterAll(() => {
  process.env = savedEnv;
});

beforeEach(() => {
  session.user = null;
});

const params = <T extends Record<string, string | string[]>>(value: T) => ({ params: Promise.resolve(value) });

function post(body: unknown, headers: Record<string, string> = {}): Request {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return new Request(`${ORIGIN}/api/admin/help-articles/proposals`, {
    method: 'POST',
    headers: { 'content-type': 'application/json', origin: ORIGIN, 'content-length': String(text.length), ...headers },
    body: text,
  });
}

const validBody = {
  articleId: '1060000154481',
  editedMarkdown: '---\nx: 1\n---\nbody',
  expectedBlobSha: 'a'.repeat(40),
  expectedBaseCommitSha: 'b'.repeat(40),
  changeSummary: 'A meaningful change summary',
  requestId: '00000000-0000-4000-8000-000000000001',
};

describe('editor revision endpoint', () => {
  it('rejects anonymous and non-editor users', async () => {
    expect((await revisionGET(new Request(`${ORIGIN}/x`), params({ articleId: '1060000154481' }))).status).toBe(401);
    session.user = salesUser; // role "admin" alone does not grant editing
    expect((await revisionGET(new Request(`${ORIGIN}/x`), params({ articleId: '1060000154481' }))).status).toBe(403);
  });

  it('serves the deployed snapshot with writes disabled when GitHub is not configured', async () => {
    session.user = editor;
    const res = await revisionGET(new Request(`${ORIGIN}/x`), params({ articleId: '1060000154481' }));
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body).toMatchObject({ articleId: '1060000154481', source: 'local-snapshot', baseCommitSha: null, writes: { enabled: false } });
    expect(body.blobSha).toMatch(/^[0-9a-f]{40}$/);
    expect(res.headers.get('cache-control')).toBe('no-store');
  });

  it('returns 404 for unknown ids', async () => {
    session.user = editor;
    expect((await revisionGET(new Request(`${ORIGIN}/x`), params({ articleId: '..%2F..%2Fetc' }))).status).toBe(404);
  });
});

describe('proposal endpoint', () => {
  it('rejects cross-origin requests even from editors', async () => {
    session.user = editor;
    expect((await proposalsPOST(post(validBody, { origin: 'https://evil.example' }))).status).toBe(403);
    const noOrigin = post(validBody, { 'sec-fetch-site': 'cross-site' });
    noOrigin.headers.delete('origin');
    expect((await proposalsPOST(noOrigin)).status).toBe(403);
  });

  it('requires authentication and editor rights', async () => {
    expect((await proposalsPOST(post(validBody))).status).toBe(401);
    session.user = salesUser;
    expect((await proposalsPOST(post({ ...validBody, role: 'editor' }))).status).toBe(403);
  });

  it('enforces content type and body size', async () => {
    session.user = editor;
    expect((await proposalsPOST(post(validBody, { 'content-type': 'text/plain' }))).status).toBe(415);
    expect((await proposalsPOST(post({ ...validBody, editedMarkdown: 'x'.repeat(400 * 1024) }))).status).toBe(413);
    expect((await proposalsPOST(post('{not json'))).status).toBe(400);
  });

  it('rejects spoofed target fields and reports disabled writes without side effects', async () => {
    session.user = editor;
    const spoofed = await proposalsPOST(post({ ...validBody, repo: 'someone/else', branch: 'main', path: '../../.env' }));
    expect(spoofed.status).toBe(400);
    const disabled = await proposalsPOST(post(validBody));
    expect(disabled.status).toBe(503);
    expect((await disabled.json()).code).toBe('WRITES_DISABLED');
  });
});

describe('other endpoints', () => {
  it('session endpoint exposes only the edit capability', async () => {
    expect((await sessionGET()).status).toBe(401);
    session.user = salesUser;
    expect(await (await sessionGET()).json()).toEqual({ authenticated: true, canEdit: false });
    session.user = editor;
    expect(await (await sessionGET()).json()).toEqual({ authenticated: true, canEdit: true });
  });

  it('proposal status requires an editor and a numeric PR id', async () => {
    expect((await statusGET(new Request(`${ORIGIN}/x`), params({ number: '1' }))).status).toBe(401);
    session.user = editor;
    expect((await statusGET(new Request(`${ORIGIN}/x`), params({ number: 'abc' }))).status).toBe(404);
  });

  it('asset endpoint requires a session and only serves scanned keys', async () => {
    expect((await assetGET(new Request(`${ORIGIN}/x`), params({ key: ['a.png'] }))).status).toBe(401);
    session.user = salesUser;
    expect((await assetGET(new Request(`${ORIGIN}/x`), params({ key: ['..', '..', 'package.json'] }))).status).toBe(404);
    expect((await assetGET(new Request(`${ORIGIN}/x`), params({ key: ['IntoAEC Help', 'Lead', 'x.png'] }))).status).toBe(404);
  });
});
