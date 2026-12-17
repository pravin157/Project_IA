// In-memory GitHub REST fake implementing only the endpoints the proposal
// workflow uses. Records every call so tests can assert exact arguments.
import crypto from 'node:crypto';
import { gitBlobSha } from '@/backend/help-articles/content-parser';
import type { FetchLike } from '@/backend/help-articles/github-client';

export interface RecordedCall {
  method: string;
  path: string;
  query: Record<string, string>;
  body: Record<string, unknown> | null;
}

type Files = Map<string, string>;

interface Pull {
  number: number;
  title: string;
  body: string;
  head: string;
  base: string;
  baseSha: string;
  state: 'open' | 'closed';
  merged: boolean;
}

export interface Failure {
  match: (call: RecordedCall) => boolean;
  /** Return a response (status/body/headers) or throw to simulate network errors. */
  respond: () => { status: number; body?: unknown; headers?: Record<string, string> };
  times?: number;
}

export class FakeGitHub {
  readonly owner = 'acme';
  readonly repo = 'portal';
  commits = new Map<string, Files>();
  refs = new Map<string, string>();
  pulls: Pull[] = [];
  calls: RecordedCall[] = [];
  failures: Failure[] = [];
  private counter = 0;

  constructor(initialFiles: Record<string, string>, baseBranch = 'main') {
    const sha = this.commit(new Map(Object.entries(initialFiles)));
    this.refs.set(baseBranch, sha);
  }

  private commit(files: Files): string {
    const sha = crypto.createHash('sha1').update(`commit-${++this.counter}`).digest('hex');
    this.commits.set(sha, files);
    return sha;
  }

  /** Simulates someone else committing to a branch. */
  pushToBranch(branch: string, path: string, content: string): string {
    const head = this.refs.get(branch)!;
    const files = new Map(this.commits.get(head)!);
    files.set(path, content);
    const sha = this.commit(files);
    this.refs.set(branch, sha);
    return sha;
  }

  fileAt(branch: string, path: string): string | undefined {
    const head = this.refs.get(branch);
    return head ? this.commits.get(head)?.get(path) : undefined;
  }

  callsMatching(method: string, pathPart: string): RecordedCall[] {
    return this.calls.filter((c) => c.method === method && c.path.includes(pathPart));
  }

  private json(status: number, body: unknown, headers: Record<string, string> = {}): Response {
    return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'content-type': 'application/json', ...headers } });
  }

  private rawPull(p: Pull) {
    return {
      number: p.number,
      html_url: `https://github.com/${this.owner}/${this.repo}/pull/${p.number}`,
      state: p.state,
      merged_at: p.merged ? '2026-01-01T00:00:00Z' : null,
      draft: false,
      title: p.title,
      updated_at: '2026-01-01T00:00:00Z',
      head: { ref: p.head, repo: { full_name: `${this.owner}/${this.repo}` } },
      base: { ref: p.base, sha: p.baseSha },
    };
  }

  fetch: FetchLike = async (input, init) => {
    const url = new URL(input);
    const method = (init.method ?? 'GET').toUpperCase();
    const prefix = `/repos/${this.owner}/${this.repo}`;
    const path = decodeURIComponent(url.pathname.startsWith(prefix) ? url.pathname.slice(prefix.length) : url.pathname);
    const query = Object.fromEntries(url.searchParams.entries());
    const body = typeof init.body === 'string' ? (JSON.parse(init.body) as Record<string, unknown>) : null;
    const call: RecordedCall = { method, path, query, body };
    this.calls.push(call);

    const auth = new Headers(init.headers).get('authorization');
    if (auth !== 'Bearer test-token') return this.json(401, { message: 'Bad credentials' });

    const failure = this.failures.find((f) => f.match(call));
    if (failure) {
      failure.times = (failure.times ?? 1) - 1;
      if (failure.times <= 0) this.failures.splice(this.failures.indexOf(failure), 1);
      const r = failure.respond();
      return this.json(r.status, r.body ?? { message: 'failure' }, r.headers);
    }

    // GET /git/ref/heads/{branch}
    let m = path.match(/^\/git\/ref\/heads\/(.+)$/);
    if (m && method === 'GET') {
      const sha = this.refs.get(m[1]);
      return sha ? this.json(200, { ref: `refs/heads/${m[1]}`, object: { sha, type: 'commit' } }) : this.json(404, { message: 'Not Found' });
    }
    if (path === '/git/refs' && method === 'POST') {
      const ref = String(body!.ref).replace(/^refs\/heads\//, '');
      if (this.refs.has(ref)) return this.json(422, { message: 'Reference already exists' });
      if (!this.commits.has(String(body!.sha))) return this.json(422, { message: 'Object does not exist' });
      this.refs.set(ref, String(body!.sha));
      return this.json(201, { ref: body!.ref, object: { sha: body!.sha } });
    }
    m = path.match(/^\/contents\/(.+)$/);
    if (m && method === 'GET') {
      const ref = query.ref;
      const commitSha = this.commits.has(ref) ? ref : this.refs.get(ref);
      const content = commitSha ? this.commits.get(commitSha)?.get(m[1]) : undefined;
      if (content === undefined) return this.json(404, { message: 'Not Found' });
      return this.json(200, { type: 'file', sha: gitBlobSha(content), encoding: 'base64', content: Buffer.from(content, 'utf8').toString('base64') });
    }
    if (m && method === 'PUT') {
      const branch = String(body!.branch);
      const head = this.refs.get(branch);
      if (!head) return this.json(404, { message: 'Branch not found' });
      const files = new Map(this.commits.get(head)!);
      const current = files.get(m[1]);
      if (current === undefined || gitBlobSha(current) !== body!.sha) return this.json(409, { message: 'sha does not match' });
      const content = Buffer.from(String(body!.content), 'base64').toString('utf8');
      files.set(m[1], content);
      const sha = this.commit(files);
      this.refs.set(branch, sha);
      return this.json(200, { content: { sha: gitBlobSha(content) }, commit: { sha } });
    }
    if (path === '/pulls' && method === 'GET') {
      let list = this.pulls;
      if (query.head) list = list.filter((p) => `${this.owner}:${p.head}` === query.head);
      if (query.base) list = list.filter((p) => p.base === query.base);
      if (query.state && query.state !== 'all') list = list.filter((p) => p.state === query.state);
      return this.json(200, list.map((p) => this.rawPull(p)));
    }
    if (path === '/pulls' && method === 'POST') {
      const head = String(body!.head);
      if (!this.refs.has(head)) return this.json(422, { message: 'head invalid' });
      if (this.pulls.some((p) => p.head === head && p.state === 'open')) return this.json(422, { message: 'A pull request already exists' });
      const pull: Pull = {
        number: this.pulls.length + 1,
        title: String(body!.title),
        body: String(body!.body),
        head,
        base: String(body!.base),
        baseSha: this.refs.get(String(body!.base))!,
        state: 'open',
        merged: false,
      };
      this.pulls.push(pull);
      return this.json(201, this.rawPull(pull));
    }
    m = path.match(/^\/pulls\/(\d+)$/);
    if (m && method === 'GET') {
      const pull = this.pulls.find((p) => p.number === Number(m![1]));
      return pull ? this.json(200, this.rawPull(pull)) : this.json(404, { message: 'Not Found' });
    }
    return this.json(404, { message: `Unhandled ${method} ${path}` });
  };
}
