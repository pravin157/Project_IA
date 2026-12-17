import 'server-only';
import crypto from 'node:crypto';
import { SignJWT } from 'jose';
import type { GitHubAppCredentials, GitHubTokenCredentials } from './config';
import { GITHUB_API_BASE, GitHubApiError, type FetchLike } from './github-client';

interface CachedToken {
  token: string;
  expiresAt: number;
}

const REFRESH_MARGIN_MS = 5 * 60_000;

/**
 * Returns a function that yields a short-lived GitHub installation token scoped
 * to the single configured repository with only contents/pull-requests write
 * access. Tokens are cached in memory until shortly before they expire.
 */
export function createTokenProvider(
  credentials: GitHubAppCredentials | GitHubTokenCredentials,
  repo: string,
  options: { fetch?: FetchLike; apiBase?: string; now?: () => number } = {}
): () => Promise<string> {
  if (credentials.kind === 'token') {
    const token = credentials.token;
    return async () => token;
  }

  const fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
  const apiBase = options.apiBase ?? GITHUB_API_BASE;
  const now = options.now ?? Date.now;
  let cached: CachedToken | null = null;
  let inflight: Promise<string> | null = null;

  async function mint(): Promise<string> {
    let key: crypto.KeyObject;
    try {
      key = crypto.createPrivateKey(credentials.kind === 'app' ? credentials.privateKey : '');
    } catch {
      throw new GitHubApiError('GITHUB_APP_PRIVATE_KEY could not be read.', 0, 'permission');
    }
    const issuedAt = Math.floor(now() / 1000) - 60;
    const appJwt = await new SignJWT({})
      .setProtectedHeader({ alg: 'RS256' })
      .setIssuedAt(issuedAt)
      .setExpirationTime(issuedAt + 9 * 60)
      .setIssuer((credentials as GitHubAppCredentials).appId)
      .sign(key);

    let response: Response;
    try {
      response = await fetchImpl(`${apiBase}/app/installations/${(credentials as GitHubAppCredentials).installationId}/access_tokens`, {
        method: 'POST',
        headers: {
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${appJwt}`,
          'X-GitHub-Api-Version': '2022-11-28',
          'User-Agent': 'intoaec-admin-portal-help-articles',
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          repositories: [repo],
          permissions: { contents: 'write', pull_requests: 'write', metadata: 'read' },
        }),
        signal: AbortSignal.timeout(15_000),
        cache: 'no-store',
      });
    } catch {
      throw new GitHubApiError('Could not reach GitHub to authenticate.', 0, 'unavailable');
    }
    if (!response.ok) {
      throw new GitHubApiError(
        `GitHub App authentication failed (${response.status}). Check the app installation and permissions.`,
        response.status,
        response.status >= 500 ? 'unavailable' : 'permission'
      );
    }
    const data = (await response.json()) as { token: string; expires_at: string };
    cached = { token: data.token, expiresAt: new Date(data.expires_at).getTime() };
    return data.token;
  }

  return async () => {
    if (cached && cached.expiresAt - REFRESH_MARGIN_MS > now()) return cached.token;
    if (!inflight) inflight = mint().finally(() => (inflight = null));
    return inflight;
  };
}
