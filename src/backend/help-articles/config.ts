import 'server-only';

// Server-only configuration for help articles. Never expose these values via
// NEXT_PUBLIC_ variables, API responses or logs (except the non-secret fields
// explicitly returned by `describeConfig`).

export interface GitHubAppCredentials {
  kind: 'app';
  appId: string;
  installationId: string;
  privateKey: string;
}

export interface GitHubTokenCredentials {
  kind: 'token';
  token: string;
}

export interface HelpArticlesConfig {
  /** Repository-relative content root, e.g. "content/help-articles". */
  contentRoot: string;
  owner: string | null;
  repo: string | null;
  baseBranch: string;
  writesEnabled: boolean;
  credentials: GitHubAppCredentials | GitHubTokenCredentials | null;
  /** Lower-cased emails allowed to propose edits. Empty = nobody. */
  editorEmails: ReadonlySet<string>;
  /** Problems that make GitHub reads/writes unavailable (non-secret messages). */
  configErrors: string[];
}

const OWNER_RE = /^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/;
const REPO_RE = /^[A-Za-z0-9._-]{1,100}$/;
const BRANCH_RE = /^(?!.*\.\.)(?!.*\/\/)(?!\/)(?!.*\/$)(?!.*\.lock$)[A-Za-z0-9._\/-]{1,200}$/;
export const DEFAULT_CONTENT_ROOT = 'content/help-articles';

export function isSafeContentRoot(value: string): boolean {
  if (!value || value.length > 200) return false;
  if (value.startsWith('/') || value.includes('\\') || /^[A-Za-z]:/.test(value)) return false;
  const parts = value.split('/');
  return parts.every((p) => p !== '' && p !== '.' && p !== '..' && !p.startsWith('.') && /^[A-Za-z0-9 _.'&-]+$/.test(p));
}

function readBool(value: string | undefined): boolean {
  return value?.trim().toLowerCase() === 'true';
}

/** Reads config from an env object (injectable for tests). */
export function loadHelpArticlesConfig(env: NodeJS.ProcessEnv = process.env): HelpArticlesConfig {
  const configErrors: string[] = [];

  const rawRoot = (env.HELP_ARTICLES_CONTENT_ROOT ?? DEFAULT_CONTENT_ROOT).trim().replace(/\/+$/, '');
  let contentRoot = DEFAULT_CONTENT_ROOT;
  if (isSafeContentRoot(rawRoot)) contentRoot = rawRoot;
  else configErrors.push('HELP_ARTICLES_CONTENT_ROOT must be a relative path inside the repository.');

  const owner = env.HELP_ARTICLES_GITHUB_OWNER?.trim() || null;
  const repo = env.HELP_ARTICLES_GITHUB_REPO?.trim() || null;
  if (!owner || !repo) configErrors.push('GitHub repository is not configured.');
  else {
    if (!OWNER_RE.test(owner)) configErrors.push('HELP_ARTICLES_GITHUB_OWNER is invalid.');
    if (!REPO_RE.test(repo)) configErrors.push('HELP_ARTICLES_GITHUB_REPO is invalid.');
  }

  const baseBranch = env.HELP_ARTICLES_BASE_BRANCH?.trim() || 'main';
  if (!BRANCH_RE.test(baseBranch)) configErrors.push('HELP_ARTICLES_BASE_BRANCH is invalid.');

  let credentials: HelpArticlesConfig['credentials'] = null;
  const appId = env.GITHUB_APP_ID?.trim();
  const installationId = env.GITHUB_APP_INSTALLATION_ID?.trim();
  const privateKey = env.GITHUB_APP_PRIVATE_KEY?.trim();
  if (appId && installationId && privateKey) {
    if (!/^\d+$/.test(appId) || !/^\d+$/.test(installationId)) {
      configErrors.push('GITHUB_APP_ID and GITHUB_APP_INSTALLATION_ID must be numeric.');
    } else {
      // Vercel/.env values often store the PEM with literal "\n" sequences.
      credentials = { kind: 'app', appId, installationId, privateKey: privateKey.replace(/\\n/g, '\n') };
    }
  } else if (env.GITHUB_CONTENT_TOKEN?.trim()) {
    // Fine-grained PAT fallback is for authorized local development only.
    if (env.NODE_ENV === 'production') {
      configErrors.push('GITHUB_CONTENT_TOKEN is ignored in production; configure the GitHub App.');
    } else {
      credentials = { kind: 'token', token: env.GITHUB_CONTENT_TOKEN.trim() };
    }
  }
  if (!credentials) configErrors.push('GitHub credentials are not configured.');

  const editorEmails = new Set(
    (env.HELP_ARTICLES_EDITOR_EMAILS ?? '')
      .split(',')
      .map((e) => e.trim().toLowerCase())
      .filter((e) => /^[^\s@]+@[^\s@]+$/.test(e))
  );

  return {
    contentRoot,
    owner,
    repo,
    baseBranch,
    writesEnabled: readBool(env.HELP_ARTICLES_WRITES_ENABLED),
    credentials,
    editorEmails,
    configErrors,
  };
}

let cached: HelpArticlesConfig | null = null;
export function getHelpArticlesConfig(): HelpArticlesConfig {
  if (!cached || process.env.NODE_ENV !== 'production') cached = loadHelpArticlesConfig();
  return cached;
}

export function isGitHubConfigured(config: HelpArticlesConfig): boolean {
  return config.configErrors.length === 0 && !!config.owner && !!config.repo && !!config.credentials;
}

/** Why submissions are unavailable, or null when they are allowed. */
export function writeDisabledReason(config: HelpArticlesConfig): string | null {
  if (!config.writesEnabled) {
    return 'Submitting changes is turned off for this environment (HELP_ARTICLES_WRITES_ENABLED is not true).';
  }
  if (!isGitHubConfigured(config)) {
    return `GitHub integration is not configured: ${config.configErrors.join(' ')}`;
  }
  return null;
}
