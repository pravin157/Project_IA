import 'server-only';

// Minimal typed GitHub REST client for the help-article workflow. Only the
// endpoints needed to read a file, create a branch, commit one file and open a
// pull request are implemented. No git/gh CLI and no filesystem writes.

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export type GitHubErrorCode = 'not_found' | 'permission' | 'rate_limited' | 'conflict' | 'validation' | 'unavailable' | 'unknown';

export class GitHubApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code: GitHubErrorCode,
    readonly retryAfterSeconds: number | null = null
  ) {
    super(message);
    this.name = 'GitHubApiError';
  }
}

export interface GitHubFile {
  sha: string;
  /** Decoded UTF-8 content. */
  content: string;
}

export interface PullInfo {
  number: number;
  url: string;
  state: 'open' | 'closed';
  merged: boolean;
  draft: boolean;
  title: string;
  headRef: string;
  headRepoFullName: string | null;
  baseRef: string;
  baseSha: string;
  updatedAt: string;
}

export interface GitHubClientOptions {
  owner: string;
  repo: string;
  getToken: () => Promise<string>;
  fetch?: FetchLike;
  apiBase?: string;
  timeoutMs?: number;
}

export const GITHUB_API_BASE = 'https://api.github.com';
const USER_AGENT = 'intoaec-admin-portal-help-articles';

export function encodeRepoPath(path: string): string {
  return path.split('/').map(encodeURIComponent).join('/');
}

function classify(status: number, headers: Headers, message: string): { code: GitHubErrorCode; retryAfter: number | null } {
  const retryAfterHeader = headers.get('retry-after');
  const remaining = headers.get('x-ratelimit-remaining');
  const reset = headers.get('x-ratelimit-reset');
  const isRateLimit = status === 429 || (status === 403 && (remaining === '0' || /rate limit/i.test(message)));
  if (isRateLimit) {
    let retryAfter: number | null = retryAfterHeader ? Number(retryAfterHeader) : null;
    if (retryAfter === null && reset) retryAfter = Math.max(0, Number(reset) - Math.floor(Date.now() / 1000));
    return { code: 'rate_limited', retryAfter: Number.isFinite(retryAfter) ? retryAfter : null };
  }
  if (status === 401 || status === 403) return { code: 'permission', retryAfter: null };
  if (status === 404) return { code: 'not_found', retryAfter: null };
  if (status === 409) return { code: 'conflict', retryAfter: null };
  if (status === 422) return { code: 'validation', retryAfter: null };
  if (status >= 500) return { code: 'unavailable', retryAfter: null };
  return { code: 'unknown', retryAfter: null };
}

interface RawPull {
  number: number;
  html_url: string;
  state: 'open' | 'closed';
  merged_at: string | null;
  draft?: boolean;
  title: string;
  updated_at: string;
  head: { ref: string; repo: { full_name: string } | null };
  base: { ref: string; sha: string };
}

function toPullInfo(raw: RawPull): PullInfo {
  return {
    number: raw.number,
    url: raw.html_url,
    state: raw.state,
    merged: !!raw.merged_at,
    draft: !!raw.draft,
    title: raw.title,
    headRef: raw.head.ref,
    headRepoFullName: raw.head.repo?.full_name ?? null,
    baseRef: raw.base.ref,
    baseSha: raw.base.sha,
    updatedAt: raw.updated_at,
  };
}

export class GitHubContentClient {
  private readonly fetchImpl: FetchLike;
  private readonly apiBase: string;
  private readonly timeoutMs: number;

  constructor(private readonly options: GitHubClientOptions) {
    this.fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
    this.apiBase = options.apiBase ?? GITHUB_API_BASE;
    this.timeoutMs = options.timeoutMs ?? 15_000;
  }

  get repoFullName(): string {
    return `${this.options.owner}/${this.options.repo}`;
  }

  private repoUrl(suffix: string): string {
    return `${this.apiBase}/repos/${encodeURIComponent(this.options.owner)}/${encodeURIComponent(this.options.repo)}${suffix}`;
  }

  private async request<T>(method: string, url: string, body?: unknown): Promise<T> {
    const token = await this.options.getToken();
    let response: Response;
    try {
      response = await this.fetchImpl(url, {
        method,
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${token}`,
          'X-GitHub-Api-Version': '2022-11-28',
          'User-Agent': USER_AGENT,
          ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: AbortSignal.timeout(this.timeoutMs),
        cache: 'no-store',
      });
    } catch (error: unknown) {
      const timedOut = error instanceof Error && (error.name === 'TimeoutError' || error.name === 'AbortError');
      throw new GitHubApiError(timedOut ? 'GitHub did not respond in time.' : 'Could not reach GitHub.', 0, 'unavailable');
    }
    if (response.status === 204) return undefined as T;
    const text = await response.text();
    let json: unknown = null;
    try {
      json = text ? JSON.parse(text) : null;
    } catch {
      json = null;
    }
    if (!response.ok) {
      const message = (json && typeof json === 'object' && 'message' in json && typeof json.message === 'string') ? json.message : `GitHub request failed (${response.status})`;
      const { code, retryAfter } = classify(response.status, response.headers, message);
      throw new GitHubApiError(message, response.status, code, retryAfter);
    }
    return json as T;
  }

  /** Head commit sha of a branch, or null if the branch does not exist. */
  async getBranchHeadSha(branch: string): Promise<string | null> {
    try {
      const ref = await this.request<{ object: { sha: string; type: string } }>('GET', this.repoUrl(`/git/ref/heads/${encodeRepoPath(branch)}`));
      return ref.object.sha;
    } catch (error: unknown) {
      if (error instanceof GitHubApiError && error.code === 'not_found') return null;
      throw error;
    }
  }

  /** File at `ref` (branch or commit sha), or null when absent. */
  async getFile(path: string, ref: string): Promise<GitHubFile | null> {
    try {
      const data = await this.request<{ type: string; sha: string; content?: string; encoding?: string }>(
        'GET',
        this.repoUrl(`/contents/${encodeRepoPath(path)}?ref=${encodeURIComponent(ref)}`)
      );
      if (data.type !== 'file') throw new GitHubApiError('Path is not a file.', 422, 'validation');
      if (data.encoding !== 'base64' || typeof data.content !== 'string') {
        throw new GitHubApiError('File is too large to edit through the portal.', 422, 'validation');
      }
      return { sha: data.sha, content: Buffer.from(data.content, 'base64').toString('utf8') };
    } catch (error: unknown) {
      if (error instanceof GitHubApiError && error.code === 'not_found') return null;
      throw error;
    }
  }

  async createBranch(branch: string, sha: string): Promise<void> {
    await this.request('POST', this.repoUrl('/git/refs'), { ref: `refs/heads/${branch}`, sha });
  }

  /** Updates one existing file on `branch`; GitHub rejects it if `sha` is stale. */
  async updateFile(input: { path: string; branch: string; content: string; sha: string; message: string }): Promise<{ commitSha: string; blobSha: string }> {
    const result = await this.request<{ content: { sha: string }; commit: { sha: string } }>(
      'PUT',
      this.repoUrl(`/contents/${encodeRepoPath(input.path)}`),
      {
        message: input.message,
        content: Buffer.from(input.content, 'utf8').toString('base64'),
        sha: input.sha,
        branch: input.branch,
      }
    );
    return { commitSha: result.commit.sha, blobSha: result.content.sha };
  }

  async findPullByHead(branch: string): Promise<PullInfo | null> {
    const pulls = await this.request<RawPull[]>(
      'GET',
      this.repoUrl(`/pulls?state=all&per_page=10&head=${encodeURIComponent(`${this.options.owner}:${branch}`)}`)
    );
    const match = pulls.find((p) => p.head.ref === branch);
    return match ? toPullInfo(match) : null;
  }

  async createPull(input: { title: string; head: string; base: string; body: string }): Promise<PullInfo> {
    const raw = await this.request<RawPull>('POST', this.repoUrl('/pulls'), {
      title: input.title,
      head: input.head,
      base: input.base,
      body: input.body,
      maintainer_can_modify: true,
      draft: false,
    });
    return toPullInfo(raw);
  }

  async getPull(number: number): Promise<PullInfo | null> {
    try {
      return toPullInfo(await this.request<RawPull>('GET', this.repoUrl(`/pulls/${number}`)));
    } catch (error: unknown) {
      if (error instanceof GitHubApiError && error.code === 'not_found') return null;
      throw error;
    }
  }

  async listOpenPulls(base: string): Promise<PullInfo[]> {
    const raw = await this.request<RawPull[]>('GET', this.repoUrl(`/pulls?state=open&per_page=100&base=${encodeURIComponent(base)}`));
    return raw.map(toPullInfo);
  }
}
