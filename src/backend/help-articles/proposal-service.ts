import 'server-only';
import type {
  ArticleRevision,
  PendingProposal,
  ProposalError,
  ProposalErrorCode,
  ProposalRequest,
  ProposalResponse,
  ProposalStatus,
  WriteAvailability,
} from '@/types/help-articles';
import { splitFrontmatter } from '@/shared/help-articles/frontmatter';
import type { HelpArticleActor } from './authorization';
import { getHelpArticlesConfig, isGitHubConfigured, writeDisabledReason, type HelpArticlesConfig } from './config';
import type { ParsedArticle } from './content-parser';
import { gitBlobSha } from './content-parser';
import { getHelpCorpus, type HelpCorpus } from './content-repository';
import { applyLineEndings, normalizeNewlines, validateProposedMarkdown } from './content-validation';
import { createTokenProvider } from './github-auth';
import { GitHubApiError, GitHubContentClient, type PullInfo } from './github-client';
import { logHelpArticleEvent } from './audit-log';

export const PROPOSAL_BRANCH_PREFIX = 'docs/help-articles/';
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const SHA_RE = /^[0-9a-f]{40}$/;
const ARTICLE_ID_RE = /^[A-Za-z0-9_-]{1,64}$/;
const BRANCH_ARTICLE_RE = /^docs\/help-articles\/([A-Za-z0-9_-]{1,64})-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const SUMMARY_MIN = 10;
export const SUMMARY_MAX = 500;

export interface ProposalDeps {
  config: HelpArticlesConfig;
  corpus: HelpCorpus;
  /** Null when GitHub is not configured. */
  client: GitHubContentClient | null;
}

export interface ServiceResult<T> {
  status: number;
  body: T;
}

let cachedClient: { key: string; client: GitHubContentClient } | null = null;

/** Builds dependencies from server configuration. */
export async function createDefaultDeps(): Promise<ProposalDeps> {
  const config = getHelpArticlesConfig();
  const corpus = await getHelpCorpus();
  let client: GitHubContentClient | null = null;
  if (isGitHubConfigured(config) && config.credentials && config.owner && config.repo) {
    const key = `${config.owner}/${config.repo}/${config.credentials.kind}`;
    if (!cachedClient || cachedClient.key !== key) {
      cachedClient = {
        key,
        client: new GitHubContentClient({
          owner: config.owner,
          repo: config.repo,
          getToken: createTokenProvider(config.credentials, config.repo),
        }),
      };
    }
    client = cachedClient.client;
  }
  return { config, corpus, client };
}

function error(status: number, code: ProposalErrorCode, message: string, extra: Partial<ProposalError> = {}): ServiceResult<ProposalError> {
  return { status, body: { ok: false, code, message, ...extra } };
}

function upstreamError(err: unknown): ServiceResult<ProposalError> {
  if (err instanceof GitHubApiError) {
    switch (err.code) {
      case 'rate_limited':
        return error(503, 'UPSTREAM_RATE_LIMITED', `GitHub rate limit reached. Try again${err.retryAfterSeconds ? ` in about ${Math.ceil(err.retryAfterSeconds / 60)} minute(s)` : ' later'}.`, { retryable: true });
      case 'permission':
        return error(502, 'UPSTREAM_PERMISSION', 'The portal is not allowed to write to the content repository. Ask a maintainer to check the GitHub App installation and permissions.');
      case 'unavailable':
        return error(503, 'UPSTREAM_ERROR', 'GitHub is temporarily unavailable. Your changes were not submitted; try again.', { retryable: true });
      default:
        return error(502, 'UPSTREAM_ERROR', 'GitHub rejected the request. Your changes were not submitted.', { retryable: true });
    }
  }
  return error(500, 'UPSTREAM_ERROR', 'Unexpected error while contacting GitHub.', { retryable: true });
}

/* ───────────────────────── input parsing ───────────────────────── */

export function parseProposalRequest(input: unknown): { value: ProposalRequest | null; errors: string[] } {
  const errors: string[] = [];
  if (!input || typeof input !== 'object' || Array.isArray(input)) return { value: null, errors: ['Request body must be a JSON object.'] };
  const allowed = new Set(['articleId', 'editedMarkdown', 'expectedBlobSha', 'expectedBaseCommitSha', 'changeSummary', 'requestId']);
  const record = input as Record<string, unknown>;
  for (const key of Object.keys(record)) if (!allowed.has(key)) errors.push(`Unexpected field: ${key.slice(0, 40)}`);

  const str = (k: string) => (typeof record[k] === 'string' ? (record[k] as string) : null);
  const articleId = str('articleId');
  const editedMarkdown = str('editedMarkdown');
  const expectedBlobSha = str('expectedBlobSha')?.toLowerCase() ?? null;
  const expectedBaseCommitSha = str('expectedBaseCommitSha')?.toLowerCase() ?? null;
  const changeSummary = str('changeSummary')?.trim() ?? null;
  const requestId = str('requestId')?.toLowerCase() ?? null;

  if (!articleId || !ARTICLE_ID_RE.test(articleId)) errors.push('articleId is invalid.');
  if (editedMarkdown === null) errors.push('editedMarkdown is required.');
  if (!expectedBlobSha || !SHA_RE.test(expectedBlobSha)) errors.push('expectedBlobSha must be a 40-character Git SHA.');
  if (!expectedBaseCommitSha || !SHA_RE.test(expectedBaseCommitSha)) errors.push('expectedBaseCommitSha must be a 40-character Git SHA.');
  if (!changeSummary || changeSummary.length < SUMMARY_MIN) errors.push(`Change summary must be at least ${SUMMARY_MIN} characters.`);
  else if (changeSummary.length > SUMMARY_MAX) errors.push(`Change summary must be at most ${SUMMARY_MAX} characters.`);
  if (!requestId || !UUID_RE.test(requestId)) errors.push('requestId must be a UUID.');

  if (errors.length) return { value: null, errors };
  return {
    value: {
      articleId: articleId!,
      editedMarkdown: normalizeNewlines(editedMarkdown!),
      expectedBlobSha: expectedBlobSha!,
      expectedBaseCommitSha: expectedBaseCommitSha!,
      changeSummary: changeSummary!,
      requestId: requestId!,
    },
    errors: [],
  };
}

export function proposalBranchName(articleId: string, requestId: string): string {
  return `${PROPOSAL_BRANCH_PREFIX}${articleId}-${requestId}`;
}

/* ───────────────────────── text sanitizing ───────────────────────── */

const ZERO_WIDTH_SPACE = String.fromCharCode(0x200b);

/** Makes user text safe for commit messages and PR bodies (no mentions/HTML/control chars). */
export function sanitizeForGitHub(text: string, maxLength: number): string {
  return text
    .replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, '')
    .replace(/\r\n?/g, '\n')
    .replace(/\n{3,}/g, '\n\n')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/@(?=[A-Za-z0-9_-])/g, `@${ZERO_WIDTH_SPACE}`)
    .trim()
    .slice(0, maxLength);
}

function firstLine(text: string, max: number): string {
  const line = text.split('\n')[0].trim();
  return line.length > max ? `${line.slice(0, max - 1)}…` : line;
}

function buildCommitMessage(article: ParsedArticle, summary: string, actor: HelpArticleActor, requestId: string): string {
  const safe = sanitizeForGitHub(summary, 500);
  return [
    `docs(help-articles): ${firstLine(safe, 60)}`,
    '',
    safe,
    '',
    `Article: ${sanitizeForGitHub(article.title, 200)} (${article.id})`,
    `Path: ${article.repoPath}`,
    `Proposed via IntoAEC Admin Portal by portal user ${actor.id}`,
    `Request-ID: ${requestId}`,
  ].join('\n');
}

function buildPullBody(
  article: ParsedArticle,
  summary: string,
  actor: HelpArticleActor,
  requestId: string,
  baseBranch: string,
  baseSha: string,
  blobSha: string
): string {
  return [
    '## Help article change proposal',
    '',
    `**Article:** ${sanitizeForGitHub(article.title, 200)} (\`${article.id}\`)`,
    `**File:** \`${article.repoPath}\``,
    `**Proposed by:** IntoAEC Admin Portal user ID \`${actor.id}\` (full identity is in the portal audit log)`,
    `**Based on:** \`${baseBranch}\` @ \`${baseSha}\` (article blob \`${blobSha}\`)`,
    `**Request ID:** \`${requestId}\``,
    '',
    '### Change summary',
    '',
    sanitizeForGitHub(summary, 500),
    '',
    '### Review checklist',
    '',
    '- [ ] The content is accurate and approved for publication',
    '- [ ] Only the intended Markdown file changed',
    '- [ ] Links and screenshots render correctly in the preview deployment',
    '',
    'This change is **not published** until this pull request is merged and the production deployment succeeds.',
  ].join('\n');
}

/* ───────────────────────── editor revision ───────────────────────── */

function revisionFrom(
  article: ParsedArticle,
  markdown: string,
  blobSha: string,
  baseCommitSha: string | null,
  config: HelpArticlesConfig,
  source: ArticleRevision['source'],
  writes: WriteAvailability
): ArticleRevision {
  const normalized = normalizeNewlines(markdown);
  const { frontmatterBlock, body } = splitFrontmatter(normalized);
  return {
    articleId: article.id,
    title: article.title,
    repoPath: article.repoPath,
    markdown: normalized,
    frontmatterBlock,
    body,
    blobSha,
    baseCommitSha,
    baseBranch: config.baseBranch,
    source,
    differsFromPublished: normalizeNewlines(article.markdown) !== normalized,
    writes,
  };
}

export async function getEditorRevision(articleId: string, deps: ProposalDeps): Promise<ServiceResult<ArticleRevision | ProposalError>> {
  if (!ARTICLE_ID_RE.test(articleId)) return error(404, 'NOT_FOUND', 'Article not found.');
  const article = deps.corpus.articles.get(articleId);
  if (!article) return error(404, 'NOT_FOUND', 'Article not found.');

  const localSnapshot = (reason: string): ServiceResult<ArticleRevision> => ({
    status: 200,
    body: revisionFrom(article, article.markdown, article.gitBlobSha, null, deps.config, 'local-snapshot', { enabled: false, reason }),
  });

  if (!deps.client) {
    return localSnapshot(writeDisabledReason(deps.config) ?? 'GitHub integration is not configured.');
  }
  try {
    const head = await deps.client.getBranchHeadSha(deps.config.baseBranch);
    if (!head) return localSnapshot(`Base branch "${deps.config.baseBranch}" was not found in the content repository.`);
    const file = await deps.client.getFile(article.repoPath, head);
    if (!file) {
      return localSnapshot(`This article does not exist on "${deps.config.baseBranch}" yet, so changes cannot be proposed against it.`);
    }
    const reason = writeDisabledReason(deps.config);
    return {
      status: 200,
      body: revisionFrom(article, file.content, file.sha, head, deps.config, 'github', { enabled: reason === null, reason }),
    };
  } catch (err: unknown) {
    const mapped = upstreamError(err);
    return localSnapshot(`Could not load the latest version from GitHub: ${mapped.body.message}`);
  }
}

/* ───────────────────────── submission ───────────────────────── */

export async function submitProposal(input: unknown, actor: HelpArticleActor, deps: ProposalDeps): Promise<ServiceResult<ProposalResponse>> {
  if (!actor.canEdit) return error(403, 'FORBIDDEN', 'You are not allowed to edit help articles.');

  const parsed = parseProposalRequest(input);
  if (!parsed.value) return error(400, 'INVALID_REQUEST', 'The request is invalid.', { details: parsed.errors });
  const req = parsed.value;

  const article = deps.corpus.articles.get(req.articleId);
  if (!article) return error(404, 'NOT_FOUND', 'Article not found.');

  const disabled = writeDisabledReason(deps.config);
  if (disabled || !deps.client) return error(503, 'WRITES_DISABLED', disabled ?? 'GitHub integration is not configured.');
  const client = deps.client;
  const config = deps.config;

  const branch = proposalBranchName(article.id, req.requestId);
  const articleDir = article.repoPath.slice(deps.corpus.contentRoot.length + 1).split('/').slice(0, -1).join('/');
  const audit = (event: string, extra: Record<string, unknown> = {}) =>
    logHelpArticleEvent({ event, actorId: actor.id, actorEmail: actor.email, articleId: article.id, branch, requestId: req.requestId, ...extra });

  const validate = (baseContent: string) =>
    validateProposedMarkdown({
      base: baseContent,
      edited: req.editedMarkdown,
      articleDir,
      knownArticleIds: deps.corpus.knownIds,
      knownAssets: deps.corpus.knownAssets,
    });

  const openPull = async (commitSha: string, baseSha: string, blobSha: string, outcome: 'created' | 'existing'): Promise<ServiceResult<ProposalResponse>> => {
    let pull: PullInfo;
    try {
      pull = await client.createPull({
        title: `Help article: ${firstLine(sanitizeForGitHub(article.title, 120), 70)} – ${firstLine(sanitizeForGitHub(req.changeSummary, 200), 60)}`,
        head: branch,
        base: config.baseBranch,
        body: buildPullBody(article, req.changeSummary, actor, req.requestId, config.baseBranch, baseSha, blobSha),
      });
    } catch (err: unknown) {
      audit('proposal.partial_failure', { commitSha, reason: err instanceof GitHubApiError ? err.code : 'unknown' });
      const mapped = upstreamError(err);
      return error(502, 'PARTIAL_FAILURE', 'Your change was committed to a review branch, but the pull request could not be opened. Retrying is safe and will reuse the same branch.', {
        partial: { branch, commitSha },
        retryable: true,
        details: [mapped.body.message],
      });
    }
    audit('proposal.pull_request_opened', { prNumber: pull.number, commitSha });
    return {
      status: outcome === 'created' ? 201 : 200,
      body: {
        ok: true,
        outcome,
        pullRequest: { number: pull.number, url: pull.url, state: pull.state, draft: pull.draft },
        branch,
        commitSha,
        baseBranch: config.baseBranch,
        baseCommitSha: pull.baseSha,
      },
    };
  };

  /** Retry path: the branch already exists for this request id. */
  const reconcile = async (): Promise<ServiceResult<ProposalResponse>> => {
    const branchHead = await client.getBranchHeadSha(branch);
    const fileOnBranch = await client.getFile(article.repoPath, branch);
    if (!branchHead || !fileOnBranch) {
      return error(409, 'CONFLICT', 'The review branch for this request is incomplete. Reload the article and submit again.');
    }
    const lfSha = gitBlobSha(req.editedMarkdown);
    const crlfSha = gitBlobSha(req.editedMarkdown.replace(/\n/g, '\r\n'));
    const alreadyCommitted = fileOnBranch.sha === lfSha || fileOnBranch.sha === crlfSha;

    if (!alreadyCommitted) {
      if (fileOnBranch.sha !== req.expectedBlobSha) {
        audit('proposal.request_id_reused');
        return error(409, 'REQUEST_ID_REUSED', 'This submission ID was already used for different content. Review your changes and submit again.');
      }
      // Branch was created but the commit never landed: finish the commit now.
      const validation = validate(fileOnBranch.content);
      if (validation.unchanged) return error(422, 'NO_CHANGES', 'There are no changes to submit.');
      if (validation.errors.length) return error(422, 'INVALID_CONTENT', 'The article has problems that must be fixed first.', { details: validation.errors });
      const commit = await client.updateFile({
        path: article.repoPath,
        branch,
        content: applyLineEndings(req.editedMarkdown, fileOnBranch.content),
        sha: fileOnBranch.sha,
        message: buildCommitMessage(article, req.changeSummary, actor, req.requestId),
      });
      audit('proposal.committed', { commitSha: commit.commitSha, resumed: true });
      return openPull(commit.commitSha, branchHead, fileOnBranch.sha, 'created');
    }

    const existing = await client.findPullByHead(branch);
    if (existing) {
      audit('proposal.retry_reused', { prNumber: existing.number });
      return {
        status: 200,
        body: {
          ok: true,
          outcome: 'existing',
          pullRequest: { number: existing.number, url: existing.url, state: existing.merged ? 'merged' : existing.state, draft: existing.draft },
          branch,
          commitSha: branchHead,
          baseBranch: config.baseBranch,
          baseCommitSha: existing.baseSha,
        },
      };
    }
    return openPull(branchHead, req.expectedBaseCommitSha, req.expectedBlobSha, 'existing');
  };

  try {
    if (await client.getBranchHeadSha(branch)) return await reconcile();

    const baseHead = await client.getBranchHeadSha(config.baseBranch);
    if (!baseHead) return error(502, 'UPSTREAM_ERROR', `Base branch "${config.baseBranch}" was not found.`);
    const baseFile = await client.getFile(article.repoPath, baseHead);
    if (!baseFile) return error(409, 'CONFLICT', `This article no longer exists on "${config.baseBranch}".`);

    if (baseFile.sha !== req.expectedBlobSha) {
      audit('proposal.conflict', { expectedBlobSha: req.expectedBlobSha, actualBlobSha: baseFile.sha });
      const reason = writeDisabledReason(config);
      return error(409, 'CONFLICT', 'Someone changed this article after you started editing. Your draft is kept; review it against the latest version before submitting again.', {
        latest: revisionFrom(article, baseFile.content, baseFile.sha, baseHead, config, 'github', { enabled: reason === null, reason }),
      });
    }
    // Policy: if the base branch moved but this article's blob is unchanged, the
    // proposal is based on the current head (other files' changes are irrelevant).

    const validation = validate(baseFile.content);
    if (validation.unchanged) return error(422, 'NO_CHANGES', 'There are no changes to submit.');
    if (validation.errors.length) {
      return error(422, 'INVALID_CONTENT', 'The article has problems that must be fixed first.', { details: validation.errors });
    }

    try {
      await client.createBranch(branch, baseHead);
    } catch (err: unknown) {
      // A concurrent duplicate request created the branch first.
      if (err instanceof GitHubApiError && err.code === 'validation') return await reconcile();
      throw err;
    }
    audit('proposal.branch_created', { baseCommitSha: baseHead, baseMoved: baseHead !== req.expectedBaseCommitSha });

    let commitSha: string;
    try {
      const commit = await client.updateFile({
        path: article.repoPath,
        branch,
        content: applyLineEndings(req.editedMarkdown, baseFile.content),
        sha: baseFile.sha,
        message: buildCommitMessage(article, req.changeSummary, actor, req.requestId),
      });
      commitSha = commit.commitSha;
    } catch (err: unknown) {
      audit('proposal.commit_failed', { reason: err instanceof GitHubApiError ? err.code : 'unknown' });
      const mapped = upstreamError(err);
      return error(mapped.status, mapped.body.code === 'UPSTREAM_ERROR' ? 'PARTIAL_FAILURE' : mapped.body.code, `A review branch was created but the change could not be committed. ${mapped.body.message} Retrying is safe.`, {
        partial: { branch, commitSha: null },
        retryable: true,
      });
    }
    audit('proposal.committed', { commitSha });
    return await openPull(commitSha, baseHead, baseFile.sha, 'created');
  } catch (err: unknown) {
    audit('proposal.upstream_error', { reason: err instanceof GitHubApiError ? err.code : 'unknown' });
    return upstreamError(err);
  }
}

/* ───────────────────────── status ───────────────────────── */

function isPortalProposal(pull: PullInfo, deps: ProposalDeps): boolean {
  return (
    pull.headRef.startsWith(PROPOSAL_BRANCH_PREFIX) &&
    pull.baseRef === deps.config.baseBranch &&
    (pull.headRepoFullName === null || pull.headRepoFullName.toLowerCase() === `${deps.config.owner}/${deps.config.repo}`.toLowerCase())
  );
}

export async function getProposalStatus(number: number, deps: ProposalDeps): Promise<ServiceResult<ProposalStatus | ProposalError>> {
  if (!Number.isInteger(number) || number < 1 || number > 1_000_000_000) return error(404, 'NOT_FOUND', 'Proposal not found.');
  if (!deps.client) return error(503, 'WRITES_DISABLED', 'GitHub integration is not configured.');
  try {
    const pull = await deps.client.getPull(number);
    if (!pull || !isPortalProposal(pull, deps)) return error(404, 'NOT_FOUND', 'Proposal not found.');
    return {
      status: 200,
      body: { number: pull.number, url: pull.url, state: pull.state, merged: pull.merged, draft: pull.draft, branch: pull.headRef, title: pull.title, updatedAt: pull.updatedAt },
    };
  } catch (err: unknown) {
    return upstreamError(err);
  }
}

export async function listPendingProposals(deps: ProposalDeps): Promise<PendingProposal[] | null> {
  if (!deps.client) return null;
  try {
    const pulls = await deps.client.listOpenPulls(deps.config.baseBranch);
    return pulls
      .filter((p) => isPortalProposal(p, deps))
      .map((p) => {
        const match = p.headRef.match(BRANCH_ARTICLE_RE);
        return match ? { articleId: match[1], number: p.number, url: p.url, title: p.title, branch: p.headRef, updatedAt: p.updatedAt } : null;
      })
      .filter((p): p is PendingProposal => p !== null);
  } catch {
    return null;
  }
}
