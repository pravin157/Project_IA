import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { FAQS, FaqSection } from '@/modules/help-articles/components/FaqSection';
import { MarkdownArticle } from '@/modules/help-articles/components/MarkdownArticle';
import { MAX_UPLOAD_BYTES, normalizeUploadTitle, titleKey, uploadFileProblem, uploadTitleProblem } from '@/shared/help-articles/upload';
import { buildCorpus } from '@/backend/help-articles/content-repository';
import { searchDocuments } from '@/backend/help-articles/search';
import { loadCorpusFrom } from './support/load-corpus';

// As in kb-routes.test.ts: the session is controlled, the Python service is a stubbed fetch.
const session = vi.hoisted(() => ({ user: null as null | { sub: string; email: string; role: string } }));
vi.mock('@/backend/auth/tokens', () => ({ getSessionUser: async () => session.user }));

const ORIGIN = 'http://localhost:3000';
const TOKEN = 'x'.repeat(32);
const ID = 'a'.repeat(32);
const user = { sub: '42', email: 'someone@intoaec.ai', role: 'user' };
const savedEnv = { ...process.env };
const draft = { id: ID, articleId: 'manual_0123456789ab', status: 'ready', title: 'Guide', markdown: 'Text', images: [], published: null };

type Ctx = { params: Promise<never> };
const ctx = (params: Record<string, string>) => ({ params: Promise.resolve(params) }) as unknown as Ctx;
let create: (r: Request) => Promise<Response>;
let get: (r: Request, c: Ctx) => Promise<Response>;
let remove: (r: Request, c: Ctx) => Promise<Response>;
let publish: (r: Request, c: Ctx) => Promise<Response>;
let image: (r: Request, c: Ctx) => Promise<Response>;
const calls: Array<{ url: string; init?: RequestInit }> = [];
let upstream: () => Response;

beforeAll(async () => {
  Object.assign(process.env, { KB_SERVICE_URL: 'http://127.0.0.1:8765', KB_SERVICE_TOKEN: TOKEN });
  create = (await import('@/app/api/admin/help-articles/uploads/route')).POST;
  const item = await import('@/app/api/admin/help-articles/uploads/[uploadId]/route');
  get = item.GET as unknown as typeof get;
  remove = item.DELETE as unknown as typeof remove;
  publish = (await import('@/app/api/admin/help-articles/uploads/[uploadId]/publish/route')).POST as unknown as typeof publish;
  image = (await import('@/app/api/admin/help-articles/uploads/[uploadId]/images/[name]/route')).GET as unknown as typeof image;
}, 60_000);

afterAll(() => {
  process.env = savedEnv;
});

beforeEach(() => {
  session.user = user;
  calls.length = 0;
  upstream = () => Response.json(draft, { status: 201 });
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    calls.push({ url: String(url), init });
    return upstream();
  });
});

afterEach(() => vi.unstubAllGlobals());

const req = (method: string, body?: BodyInit, headers: Record<string, string> = {}) =>
  new Request(`${ORIGIN}/api/admin/help-articles/uploads`, { method, body, headers: { origin: ORIGIN, ...headers } });
const file = (name: string, body: BodyInit = '%PDF-1.7', headers = {}) => req('POST', body, { 'x-file-name': encodeURIComponent(name), ...headers });
const json = (value: unknown, headers = {}) => req('POST', JSON.stringify(value), { 'content-type': 'application/json', ...headers });

describe('FAQ section', () => {
  it('links each question to an article that exists', async () => {
    const { articles } = await loadCorpusFrom('content/help-articles');
    const html = renderToStaticMarkup(<FaqSection articleIds={articles} />);
    expect([...html.matchAll(/href="([^"]+)"/g)].map((m) => m[1])).toEqual(FAQS.map((f) => `/dashboard/help-articles/${f.articleId}`));
    expect(FAQS).toHaveLength(3);
  }, 60_000);

  it('leaves out a question whose article was removed', () => {
    expect(renderToStaticMarkup(<FaqSection articleIds={new Set([FAQS[0].articleId])} />).match(/<a /g)).toHaveLength(1);
    expect(renderToStaticMarkup(<FaqSection articleIds={new Set()} />)).toBe('');
  });
});

describe('upload rules', () => {
  it('checks type, size and title', () => {
    expect(uploadFileProblem('Guide.PDF', 10)).toBeNull();
    expect(uploadFileProblem('a.docx', MAX_UPLOAD_BYTES)).toBeNull();
    expect(uploadFileProblem('a.docx', MAX_UPLOAD_BYTES + 1)?.code).toBe('TOO_LARGE');
    for (const name of ['rates.xlsx', 'rates.XLSM', 'list.csv']) expect(uploadFileProblem(name, 10)).toBeNull();
    expect(uploadFileProblem('a.xls', 10)?.message).toMatch(/\.xlsx/);
    expect(uploadFileProblem('a.xlsb', 10)?.code).toBe('UNSUPPORTED_TYPE');
    expect(uploadFileProblem('a.pdf', 0)?.code).toBe('EMPTY_FILE');
    expect(uploadFileProblem('a.doc', 10)?.message).toMatch(/\.docx/);
    expect(uploadFileProblem('a.pdf.exe', 10)?.code).toBe('UNSUPPORTED_TYPE');
    expect(uploadTitleProblem(' ab ')).not.toBeNull();
    expect(uploadTitleProblem('---')).not.toBeNull();
    expect(uploadTitleProblem('Über uns')).toBeNull();
    expect(normalizeUploadTitle('  a \n b ')).toBe('a b');
    expect(titleKey('Convert a  LEAD?')).toBe(titleKey('convert a lead'));
  });
});

describe('upload endpoints', () => {
  it('require a session, the same origin and a valid id', async () => {
    const c = ctx({ uploadId: ID, name: 'img-001.png' });
    expect((await create(file('a.pdf', 'x', { origin: 'https://evil.example' }))).status).toBe(403);
    expect((await publish(json({}, { origin: 'https://evil.example' }), c)).status).toBe(403);
    expect((await remove(req('DELETE', undefined, { origin: 'https://evil.example' }), c)).status).toBe(403);
    session.user = null;
    for (const r of [await create(file('a.pdf')), await get(req('GET'), c), await publish(json({}), c), await remove(req('DELETE'), c), await image(req('GET'), c)]) {
      expect(r.status).toBe(401);
    }
    session.user = user;
    expect((await get(req('GET'), ctx({ uploadId: '../../sync' }))).status).toBe(404);
    expect((await image(req('GET'), ctx({ uploadId: ID, name: '../draft.json' }))).status).toBe(404);
    expect(calls).toHaveLength(0);
  });

  it('rejects bad files before contacting the service', async () => {
    expect((await create(file('a.exe'))).status).toBe(415);
    expect((await create(file('a.pdf', ''))).status).toBe(400);
    expect((await create(file('a.pdf', 'x', { 'content-length': String(MAX_UPLOAD_BYTES + 1) }))).status).toBe(413);
    expect((await create(file('a.pdf', new Uint8Array(MAX_UPLOAD_BYTES + 1)))).status).toBe(413);
    expect(calls).toHaveLength(0);
  });

  it('forwards the document with its encoded name and hides the token', async () => {
    const response = await create(file('Dröne guide.pdf'));
    expect(response.status).toBe(201);
    expect(calls[0].url).toBe('http://127.0.0.1:8765/uploads');
    const headers = calls[0].init?.headers as Record<string, string>;
    expect(decodeURIComponent(headers['X-File-Name'])).toBe('Dröne guide.pdf');
    expect(headers['X-KB-Token']).toBe(TOKEN);
    expect(Buffer.from(calls[0].init?.body as ArrayBuffer).toString()).toBe('%PDF-1.7');
    expect(await response.text()).not.toContain(TOKEN);
  });

  it('passes on readable errors with the existing article', async () => {
    const article = { id: '1', title: 'Old', category: 'Lead' };
    upstream = () => Response.json({ error: 'Already uploaded.', code: 'DUPLICATE_FILE', article }, { status: 409 });
    const duplicate = await create(file('a.pdf'));
    expect(duplicate.status).toBe(409);
    expect(await duplicate.json()).toEqual({ ok: false, code: 'DUPLICATE_FILE', message: 'Already uploaded.', article });
    upstream = () => Response.json({ error: 'This document only contains images.', code: 'NO_TEXT', article: null }, { status: 422 });
    expect((await (await create(file('a.pdf'))).json()).message).toMatch(/only contains images/);
    upstream = () => Response.json({ error: 'not found' }, { status: 404 });
    const old = await create(file('a.pdf'));
    expect(old.status).toBe(503);
    expect(await old.json()).toMatchObject({ code: 'SERVICE_OUTDATED', message: expect.stringMatching(/start it again/) });
    upstream = () => {
      throw new TypeError('fetch failed');
    };
    expect((await (await create(file('a.pdf'))).json()).code).toBe('SERVICE_UNAVAILABLE');
  });

  it('publishes only into a folder that exists, using its real path and display name', async () => {
    const c = ctx({ uploadId: ID });
    upstream = () => Response.json({ ...draft, status: 'publishing' }, { status: 202 });
    expect((await publish(json({ title: 'Guide', folderKey: '../../x' }), c)).status).toBe(400);
    expect((await publish(json({ title: '', folderKey: 'intoaec-help/lead' }), c)).status).toBe(400);
    expect(calls).toHaveLength(0);
    expect((await publish(json({ title: ' My  guide ', folderKey: 'intoaec-help/invite-users-vendors' }), c)).status).toBe(202);
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({
      title: 'My guide',
      folder: ['IntoAEC Help', 'Invite Users-Vendors'],
      category: 'Invite Users/Vendors',
      parent_category: 'IntoAEC Help',
      create_folder: false,
    });
  }, 60_000);

  it('creates a new folder only inside an existing section and under a free name', async () => {
    const c = ctx({ uploadId: ID });
    upstream = () => Response.json({ ...draft, status: 'publishing' }, { status: 202 });
    const attempt = (groupKey: string, name: unknown) => publish(json({ title: 'Guide', newFolder: { groupKey, name } }), c);
    for (const [group, name, code] of [
      ['nope', 'Site visits', 'INVALID_FOLDER'],
      ['intoaec-help', '..', 'INVALID_FOLDER_NAME'],
      ['intoaec-help', 'Images', 'INVALID_FOLDER_NAME'],
      ['intoaec-help', undefined, 'INVALID_FOLDER_NAME'],
      ['intoaec-help', 'invite  users - vendors', 'FOLDER_EXISTS'],
    ] as const) {
      expect((await (await attempt(group, name)).json()).code).toBe(code);
    }
    expect((await publish(json({ title: 'Guide', newFolder: null, folderKey: 'intoaec-help/lead' }), c)).status).toBe(400);
    expect(calls).toHaveLength(0);
    expect((await attempt('intoaec-help', ' Site  visits ')).status).toBe(202);
    expect(JSON.parse(String(calls[0].init?.body))).toEqual({
      title: 'Guide',
      folder: ['IntoAEC Help', 'Site visits'],
      category: 'Site visits',
      parent_category: 'IntoAEC Help',
      create_folder: true,
    });
  }, 60_000);

  it('deletes uploaded articles only', async () => {
    const { DELETE } = await import('@/app/api/admin/help-articles/articles/[articleId]/route');
    const del = (articleId: string, headers = {}) => DELETE(req('DELETE', undefined, headers), { params: Promise.resolve({ articleId }) });
    upstream = () => Response.json({ ok: true });
    expect((await del(draft.articleId, { origin: 'https://evil.example' })).status).toBe(403);
    expect((await (await del('1060000155647')).json()).code).toBe('NOT_AN_UPLOAD');
    session.user = null;
    expect((await del(draft.articleId)).status).toBe(401);
    expect(calls).toHaveLength(0);
    session.user = user;
    expect((await del(draft.articleId)).status).toBe(200);
    expect(calls[0]).toMatchObject({ url: `http://127.0.0.1:8765/articles/${draft.articleId}`, init: { method: 'DELETE' } });
    upstream = () => Response.json({ error: 'not found' }, { status: 404 });
    expect((await (await del(draft.articleId)).json()).code).toBe('SERVICE_OUTDATED');
    upstream = () => Response.json({ error: 'Already deleted.', code: 'NOT_FOUND', article: null }, { status: 404 });
    expect(await (await del(draft.articleId)).json()).toMatchObject({ code: 'NOT_FOUND', message: 'Already deleted.' });
  });
});

describe('published upload on the site', () => {
  it('is a normal article: listed, searchable and with local screenshots', () => {
    const id = draft.articleId;
    const raw = `---\narticle_id: ${id}\ncategory: Lead\nparent_category: IntoAEC Help\nsource: manual_upload\ntitle: Drone survey uploads\n---\n\n# Drone survey uploads\n\n1. Open flights.\n\n   ![](images/${id}/img-001.png)\n\n2. Publish the orthomosaic.\n`;
    const asset = `IntoAEC Help/Lead/images/${id}/img-001.png`;
    const corpus = buildCorpus([{ relativePath: `IntoAEC Help/Lead/Drone survey uploads-${id}.md`, raw }], [asset], 'content/help-articles');
    expect(corpus.issues).toEqual([]);
    expect(searchDocuments(corpus.searchDocs, 'orthomosaic').results[0].article).toMatchObject({ id, sourceUrl: null, folder: { name: 'Lead' } });
    const article = corpus.articles.get(id)!;
    const props = { body: article.body, title: article.title, articleDir: 'IntoAEC Help/Lead', knownArticleIds: corpus.knownIds, knownAssets: corpus.knownAssets };
    const html = renderToStaticMarkup(<MarkdownArticle {...props} />);
    expect(html).toContain(`/api/admin/help-articles/assets/IntoAEC%20Help/Lead/images/${id}/img-001.png`);
    expect(html.match(/<ol/g)).toHaveLength(1); // the screenshot does not break the numbered steps
    const preview = renderToStaticMarkup(<MarkdownArticle {...props} localImageUrl={(key) => `/draft/${key.split('/').pop()}`} />);
    expect(preview).toContain('src="/draft/img-001.png"');
  });
});
