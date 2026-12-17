import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { loadHelpArticlesConfig } from '@/backend/help-articles/config';
import type { HelpCorpus } from '@/backend/help-articles/content-repository';
import { GitHubContentClient } from '@/backend/help-articles/github-client';
import { setAuditSink } from '@/backend/help-articles/audit-log';
import { gitBlobSha } from '@/backend/help-articles/content-parser';
import {
  getEditorRevision,
  getProposalStatus,
  listPendingProposals,
  proposalBranchName,
  sanitizeForGitHub,
  submitProposal,
  type ProposalDeps,
} from '@/backend/help-articles/proposal-service';
import type { HelpArticleActor } from '@/backend/help-articles/authorization';
import type { ArticleRevision, ProposalError, ProposalSuccess } from '@/types/help-articles';
import { FakeGitHub } from './support/fake-github';
import { loadCorpusFrom } from './support/load-corpus';

const CONTENT_ROOT = 'content/help-articles';
const ARTICLE_ID = '1001';
const editor: HelpArticleActor = { id: '42', email: 'editor@intoaec.ai', role: 'user', canEdit: true };
const reader: HelpArticleActor = { id: '7', email: 'sales@intoaec.ai', role: 'admin', canEdit: false };

let corpus: HelpCorpus;
let fake: FakeGitHub;
let deps: ProposalDeps;
let auditLines: string[];
let requestCounter = 0;

const env = (overrides: Record<string, string> = {}) =>
  loadHelpArticlesConfig({
    NODE_ENV: 'test',
    HELP_ARTICLES_GITHUB_OWNER: 'acme',
    HELP_ARTICLES_GITHUB_REPO: 'portal',
    HELP_ARTICLES_BASE_BRANCH: 'main',
    HELP_ARTICLES_CONTENT_ROOT: CONTENT_ROOT,
    HELP_ARTICLES_WRITES_ENABLED: 'true',
    GITHUB_CONTENT_TOKEN: 'test-token',
    HELP_ARTICLES_EDITOR_EMAILS: 'editor@intoaec.ai',
    ...overrides,
  } as NodeJS.ProcessEnv);

function newRequestId(): string {
  requestCounter += 1;
  return `00000000-0000-4000-8000-${String(requestCounter).padStart(12, '0')}`;
}

async function revision(): Promise<ArticleRevision> {
  const res = await getEditorRevision(ARTICLE_ID, deps);
  expect(res.status).toBe(200);
  return res.body as ArticleRevision;
}

async function validRequest(overrides: Record<string, unknown> = {}) {
  const rev = await revision();
  return {
    articleId: ARTICLE_ID,
    editedMarkdown: rev.frontmatterBlock + rev.body.replace('First article', 'Updated first article'),
    expectedBlobSha: rev.blobSha,
    expectedBaseCommitSha: rev.baseCommitSha!,
    changeSummary: 'Clarify the introduction sentence',
    requestId: newRequestId(),
    ...overrides,
  };
}

const writeCalls = () => fake.calls.filter((c) => c.method !== 'GET');

beforeAll(async () => {
  corpus = await loadCorpusFrom('tests/help-articles/fixtures/content', CONTENT_ROOT);
});

beforeEach(() => {
  const files: Record<string, string> = {};
  for (const a of corpus.articles.values()) files[a.repoPath] = a.markdown;
  files['src/app/page.tsx'] = 'export default function Page() {}\n';
  fake = new FakeGitHub(files);
  deps = {
    config: env(),
    corpus,
    client: new GitHubContentClient({ owner: 'acme', repo: 'portal', getToken: async () => 'test-token', fetch: fake.fetch, timeoutMs: 1000 }),
  };
  auditLines = [];
  setAuditSink((line) => auditLines.push(line));
});

describe('getEditorRevision', () => {
  it('loads the latest GitHub revision with blob and commit sha', async () => {
    const rev = await revision();
    const article = corpus.articles.get(ARTICLE_ID)!;
    expect(rev.source).toBe('github');
    expect(rev.blobSha).toBe(gitBlobSha(article.markdown));
    expect(rev.baseCommitSha).toBe(fake.refs.get('main'));
    expect(rev.frontmatterBlock + rev.body).toBe(article.markdown);
    expect(rev.writes).toEqual({ enabled: true, reason: null });
    expect(rev.differsFromPublished).toBe(false);
  });

  it('labels a GitHub base that differs from the deployed snapshot', async () => {
    const article = corpus.articles.get(ARTICLE_ID)!;
    fake.pushToBranch('main', article.repoPath, article.markdown + '\nNewer approved line.\n');
    const rev = await revision();
    expect(rev.differsFromPublished).toBe(true);
    expect(rev.body).toContain('Newer approved line.');
  });

  it('falls back to the deployed snapshot with writes disabled when GitHub is not configured', async () => {
    const res = await getEditorRevision(ARTICLE_ID, { ...deps, config: env({ GITHUB_CONTENT_TOKEN: '' }), client: null });
    const rev = res.body as ArticleRevision;
    expect(rev.source).toBe('local-snapshot');
    expect(rev.baseCommitSha).toBeNull();
    expect(rev.writes.enabled).toBe(false);
    expect(rev.writes.reason).toMatch(/not configured/);
  });

  it('reports when the article does not exist on the base branch yet', async () => {
    fake = new FakeGitHub({ 'README.md': 'x' });
    deps.client = new GitHubContentClient({ owner: 'acme', repo: 'portal', getToken: async () => 'test-token', fetch: fake.fetch });
    const rev = (await getEditorRevision(ARTICLE_ID, deps)).body as ArticleRevision;
    expect(rev.source).toBe('local-snapshot');
    expect(rev.writes.enabled).toBe(false);
    expect(rev.writes.reason).toMatch(/does not exist on "main"/);
  });

  it('returns 404 for unknown or malformed ids without calling GitHub', async () => {
    expect((await getEditorRevision('9999', deps)).status).toBe(404);
    expect((await getEditorRevision('../../etc/passwd', deps)).status).toBe(404);
    expect(fake.calls).toHaveLength(0);
  });
});

describe('submitProposal', () => {
  it('creates exactly one branch, one commit of the intended file and one PR into the base', async () => {
    const req = await validRequest();
    const mainBefore = fake.refs.get('main');
    const res = await submitProposal(req, editor, deps);

    expect(res.status).toBe(201);
    const body = res.body as ProposalSuccess;
    const branch = proposalBranchName(ARTICLE_ID, req.requestId);
    expect(body).toMatchObject({ ok: true, outcome: 'created', branch, baseBranch: 'main', baseCommitSha: mainBefore });
    expect(body.pullRequest.url).toBe('https://github.com/acme/portal/pull/1');

    // Base branch untouched; only the article changed on the review branch.
    expect(fake.refs.get('main')).toBe(mainBefore);
    const article = corpus.articles.get(ARTICLE_ID)!;
    expect(fake.fileAt(branch, article.repoPath)).toBe(req.editedMarkdown);
    const before = fake.commits.get(mainBefore!)!;
    const after = fake.commits.get(fake.refs.get(branch)!)!;
    const changed = [...after.keys()].filter((k) => after.get(k) !== before.get(k));
    expect(changed).toEqual([article.repoPath]);

    const writes = writeCalls();
    expect(writes.map((c) => `${c.method} ${c.path}`)).toEqual([
      'POST /git/refs',
      `PUT /contents/${article.repoPath}`,
      'POST /pulls',
    ]);
    expect(writes[0].body).toEqual({ ref: `refs/heads/${branch}`, sha: mainBefore });
    expect(writes[1].body).toMatchObject({ branch, sha: req.expectedBlobSha });
    expect(String(writes[1].body!.message)).toMatch(/^docs\(help-articles\): Clarify the introduction sentence/);
    expect(writes[2].body).toMatchObject({ head: branch, base: 'main', draft: false });
    expect(String(writes[2].body!.body)).toContain(article.repoPath);
    expect(String(writes[2].body!.body)).toContain('not published');
  });

  it('audit log records the actor and outcome but never content', async () => {
    const req = await validRequest();
    await submitProposal(req, editor, deps);
    const joined = auditLines.join('\n');
    expect(joined).toContain('"actorId":"42"');
    expect(joined).toContain('proposal.pull_request_opened');
    expect(joined).not.toContain('Updated first article');
    expect(joined).not.toContain('test-token');
  });

  it('rejects users who are not editors without calling GitHub', async () => {
    const res = await submitProposal(await validRequest(), reader, deps);
    expect(res.status).toBe(403);
    expect(writeCalls()).toHaveLength(0);
  });

  it('rejects when writes are disabled', async () => {
    const req = await validRequest();
    const res = await submitProposal(req, editor, { ...deps, config: env({ HELP_ARTICLES_WRITES_ENABLED: 'false' }) });
    expect(res.status).toBe(503);
    expect((res.body as ProposalError).code).toBe('WRITES_DISABLED');
    expect(writeCalls()).toHaveLength(0);
  });

  it('rejects unknown articles and client-supplied repo/path/ref fields', async () => {
    expect((await submitProposal(await validRequest({ articleId: '424242' }), editor, deps)).status).toBe(404);
    const spoof = await submitProposal(await validRequest({ path: '.github/workflows/x.yml', repo: 'other/repo', base: 'main', role: 'admin' }), editor, deps);
    expect(spoof.status).toBe(400);
    expect((spoof.body as ProposalError).details?.join(' ')).toMatch(/Unexpected field: path/);
    expect(writeCalls()).toHaveLength(0);
  });

  it.each([
    ['short summary', { changeSummary: 'fix' }],
    ['bad blob sha', { expectedBlobSha: 'abc' }],
    ['bad request id', { requestId: 'not-a-uuid' }],
    ['non-string markdown', { editedMarkdown: 42 }],
  ])('rejects invalid input: %s', async (_name, overrides) => {
    const res = await submitProposal(await validRequest(overrides), editor, deps);
    expect(res.status).toBe(400);
    expect(writeCalls()).toHaveLength(0);
  });

  it('rejects no-op edits without creating a branch', async () => {
    const rev = await revision();
    const res = await submitProposal(await validRequest({ editedMarkdown: rev.markdown }), editor, deps);
    expect(res.status).toBe(422);
    expect((res.body as ProposalError).code).toBe('NO_CHANGES');
    expect(writeCalls()).toHaveLength(0);
  });

  it('rejects frontmatter changes and dangerous content', async () => {
    const rev = await revision();
    const fm = await submitProposal(await validRequest({ editedMarkdown: rev.markdown.replace("article_id: '1001'", "article_id: '2002'") }), editor, deps);
    expect(fm.status).toBe(422);
    expect((fm.body as ProposalError).details?.join(' ')).toMatch(/metadata/);

    const script = await submitProposal(await validRequest({ editedMarkdown: rev.markdown + '\n<script>alert(1)</script>\n' }), editor, deps);
    expect(script.status).toBe(422);
    const js = await submitProposal(await validRequest({ editedMarkdown: rev.markdown + '\n[x](javascript:alert(1))\n' }), editor, deps);
    expect(js.status).toBe(422);
    const img = await submitProposal(await validRequest({ editedMarkdown: rev.markdown + '\n![x](https://evil.example.com/p.png)\n' }), editor, deps);
    expect(img.status).toBe(422);
    expect(writeCalls()).toHaveLength(0);
  });

  it('rejects oversized content', async () => {
    const rev = await revision();
    const res = await submitProposal(await validRequest({ editedMarkdown: rev.markdown + 'x'.repeat(210 * 1024) }), editor, deps);
    expect(res.status).toBe(422);
    expect(writeCalls()).toHaveLength(0);
  });

  it('returns 409 with the fresh revision when the article changed upstream', async () => {
    const req = await validRequest();
    const article = corpus.articles.get(ARTICLE_ID)!;
    fake.pushToBranch('main', article.repoPath, article.markdown + '\nSomeone else edited this.\n');
    const res = await submitProposal(req, editor, deps);
    expect(res.status).toBe(409);
    const body = res.body as ProposalError;
    expect(body.code).toBe('CONFLICT');
    expect(body.latest?.body).toContain('Someone else edited this.');
    expect(body.latest?.blobSha).not.toBe(req.expectedBlobSha);
    expect(writeCalls()).toHaveLength(0);
  });

  it('uses the current base when the branch moved but the article did not', async () => {
    const req = await validRequest();
    const newHead = fake.pushToBranch('main', 'src/app/page.tsx', 'changed elsewhere');
    const res = await submitProposal(req, editor, deps);
    expect(res.status).toBe(201);
    expect(writeCalls()[0].body).toMatchObject({ sha: newHead });
  });

  it('is idempotent: retrying the same request returns the existing PR', async () => {
    const req = await validRequest();
    const first = await submitProposal(req, editor, deps);
    const second = await submitProposal(req, editor, deps);
    expect(first.status).toBe(201);
    expect(second.status).toBe(200);
    expect((second.body as ProposalSuccess).outcome).toBe('existing');
    expect((second.body as ProposalSuccess).pullRequest.number).toBe((first.body as ProposalSuccess).pullRequest.number);
    expect(fake.pulls).toHaveLength(1);
    expect(fake.callsMatching('PUT', '/contents/')).toHaveLength(1);
  });

  it('double clicks (concurrent identical requests) produce a single PR', async () => {
    const req = await validRequest();
    const results = await Promise.all([submitProposal(req, editor, deps), submitProposal(req, editor, deps)]);
    expect(results.every((r) => r.body.ok)).toBe(true);
    expect(fake.pulls).toHaveLength(1);
    expect(fake.callsMatching('PUT', '/contents/')).toHaveLength(1);
  });

  it('rejects reuse of a request id with different content', async () => {
    const req = await validRequest();
    await submitProposal(req, editor, deps);
    const res = await submitProposal({ ...req, editedMarkdown: req.editedMarkdown + '\nMore text.\n' }, editor, deps);
    expect(res.status).toBe(409);
    expect((res.body as ProposalError).code).toBe('REQUEST_ID_REUSED');
    expect(fake.pulls).toHaveLength(1);
  });

  it('reports partial failure when the PR cannot be opened, and a retry completes it without duplicates', async () => {
    const req = await validRequest();
    fake.failures.push({ match: (c) => c.method === 'POST' && c.path === '/pulls', respond: () => ({ status: 500, body: { message: 'boom' } }) });
    const first = await submitProposal(req, editor, deps);
    expect(first.status).toBe(502);
    const err = first.body as ProposalError;
    expect(err.code).toBe('PARTIAL_FAILURE');
    expect(err.partial?.branch).toBe(proposalBranchName(ARTICLE_ID, req.requestId));
    expect(err.partial?.commitSha).toMatch(/^[0-9a-f]{40}$/);
    expect(fake.pulls).toHaveLength(0);

    const retry = await submitProposal(req, editor, deps);
    expect(retry.body.ok).toBe(true);
    expect(fake.pulls).toHaveLength(1);
    expect(fake.callsMatching('PUT', '/contents/')).toHaveLength(1);
    expect(fake.callsMatching('POST', '/git/refs')).toHaveLength(1);
  });

  it('resumes when the branch was created but the commit failed', async () => {
    const req = await validRequest();
    fake.failures.push({ match: (c) => c.method === 'PUT', respond: () => ({ status: 502, body: { message: 'bad gateway' } }) });
    const first = await submitProposal(req, editor, deps);
    expect(first.body.ok).toBe(false);
    expect((first.body as ProposalError).partial?.commitSha).toBeNull();
    const retry = await submitProposal(req, editor, deps);
    expect(retry.status).toBe(201);
    expect(fake.pulls).toHaveLength(1);
  });

  it('maps rate limits, permission errors and timeouts without claiming success', async () => {
    const req = await validRequest();
    fake.failures.push({
      match: (c) => c.method === 'GET' && c.path.startsWith('/git/ref/heads/docs'),
      respond: () => ({ status: 403, body: { message: 'API rate limit exceeded' }, headers: { 'x-ratelimit-remaining': '0', 'retry-after': '120' } }),
    });
    const limited = await submitProposal(req, editor, deps);
    expect(limited.status).toBe(503);
    expect((limited.body as ProposalError).code).toBe('UPSTREAM_RATE_LIMITED');

    fake.failures.push({ match: (c) => c.method === 'POST' && c.path === '/git/refs', respond: () => ({ status: 403, body: { message: 'Resource not accessible by integration' } }) });
    const denied = await submitProposal(req, editor, deps);
    expect(denied.status).toBe(502);
    expect((denied.body as ProposalError).code).toBe('UPSTREAM_PERMISSION');

    const timeoutClient = new GitHubContentClient({
      owner: 'acme',
      repo: 'portal',
      getToken: async () => 'test-token',
      fetch: async () => {
        throw Object.assign(new Error('timeout'), { name: 'TimeoutError' });
      },
    });
    const timedOut = await submitProposal(await validRequest(), editor, { ...deps, client: timeoutClient });
    expect(timedOut.status).toBe(503);
    expect((timedOut.body as ProposalError).retryable).toBe(true);
    expect(fake.pulls).toHaveLength(0);
  });

  it('preserves CRLF line endings of the base file', async () => {
    const article = corpus.articles.get(ARTICLE_ID)!;
    fake.pushToBranch('main', article.repoPath, article.markdown.replace(/\n/g, '\r\n'));
    const req = await validRequest();
    expect(req.editedMarkdown).not.toContain('\r');
    const res = await submitProposal(req, editor, deps);
    expect(res.status).toBe(201);
    const committed = fake.fileAt((res.body as ProposalSuccess).branch, article.repoPath)!;
    expect(committed).toContain('\r\n');
    expect(committed.replace(/\r\n/g, '\n')).toBe(req.editedMarkdown);
  });

  it('neutralizes mentions and HTML in the PR text', async () => {
    const req = await validRequest({ changeSummary: 'Ping @octocat <img src=x onerror=alert(1)> please' });
    await submitProposal(req, editor, deps);
    const prBody = fake.pulls[0].body;
    expect(prBody).not.toMatch(/@octocat/);
    expect(prBody).not.toContain('<img');
    expect(sanitizeForGitHub('a\u0000b@c', 50)).not.toContain('\u0000');
  });
});

describe('proposal status', () => {
  it('returns live status only for portal-created PRs into the configured base', async () => {
    const req = await validRequest();
    const created = (await submitProposal(req, editor, deps)).body as ProposalSuccess;
    const status = await getProposalStatus(created.pullRequest.number, deps);
    expect(status.status).toBe(200);
    expect(status.body).toMatchObject({ state: 'open', merged: false, branch: created.branch });

    fake.refs.set('feature/other', fake.refs.get('main')!);
    fake.pulls.push({ number: 99, title: 'x', body: '', head: 'feature/other', base: 'main', baseSha: '', state: 'open', merged: false });
    expect((await getProposalStatus(99, deps)).status).toBe(404);
    expect((await getProposalStatus(-1, deps)).status).toBe(404);

    const pending = await listPendingProposals(deps);
    expect(pending).toEqual([expect.objectContaining({ articleId: ARTICLE_ID, number: created.pullRequest.number })]);
  });
});
