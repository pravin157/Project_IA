// Shared help-article types. Safe for client and server code.

/** Raw frontmatter fields preserved from the vault (unknown keys kept as-is). */
export type ArticleFrontmatter = Record<string, unknown>;

export interface ArticleHeading {
  /** 2 or 3 (h2/h3); used for the on-page navigation. */
  depth: number;
  text: string;
  /** Anchor id; identical to the id the Markdown renderer assigns. */
  id: string;
}

export interface ArticleAsset {
  /** The reference exactly as written in Markdown. */
  originalSrc: string;
  alt: string;
  status: AssetStatus;
  /** Remote URL or stable storage key for local assets. */
  resolvedUrl: string | null;
  storageKey: string | null;
}

export type AssetStatus = 'remote' | 'local' | 'missing' | 'blocked';

export interface ArticleFolderRef {
  /** Stable key derived from the folder path, e.g. "intoaec-help/lead". */
  key: string;
  /** Display name, e.g. "Lead". */
  name: string;
}

export interface ArticleGroupRef {
  key: string;
  name: string;
}

export interface ArticleSummary {
  /** Stable article id (Freshdesk article id). */
  id: string;
  title: string;
  group: ArticleGroupRef;
  folder: ArticleFolderRef;
  /** Path relative to the repository root, always with forward slashes. */
  repoPath: string;
  sourceUrl: string | null;
  tags: string[];
  /** Only set when the source provides a verified date. Never invented. */
  sourceUpdatedAt: string | null;
}

export interface HelpArticle extends ArticleSummary {
  /** Full file contents (frontmatter + body), LF line endings. */
  markdown: string;
  /** Markdown body without the frontmatter block. */
  body: string;
  frontmatter: ArticleFrontmatter;
  headings: ArticleHeading[];
  /** sha256 of `markdown`. */
  contentHash: string;
  /** Git blob sha of `markdown` (matches GitHub when the file is unchanged). */
  gitBlobSha: string;
  images: ArticleAsset[];
}

export interface ArticleFolder extends ArticleFolderRef {
  group: ArticleGroupRef;
  articleCount: number;
  articles: ArticleSummary[];
}

export interface ArticleCategory extends ArticleGroupRef {
  articleCount: number;
  folders: ArticleFolder[];
}

export interface ContentIssue {
  path: string;
  message: string;
  severity: 'error' | 'warning';
}

export interface SnippetPart {
  text: string;
  match: boolean;
}

export interface SearchResult {
  article: ArticleSummary;
  score: number;
  snippet: SnippetPart[];
  matchedIn: Array<'title' | 'heading' | 'folder' | 'body'>;
}

/** One article-level hit from the semantic (pgvector) search service. */
export interface KbSearchHit {
  articleId: string;
  title: string;
  category: string;
  /** Heading path of the best-matching passage (article title first). */
  section: string[];
  snippet: string;
  /** Cosine similarity of the best passage, 0–1. */
  score: number;
  images: Array<{ key: string; width: number | null; height: number | null; description: string | null }>;
}

export interface KbSearchResponse {
  query: string;
  profile: string;
  tookMs: number;
  results: KbSearchHit[];
}

/** A semantic hit joined with the article as the site knows it. */
export interface SemanticResult {
  article: ArticleSummary;
  section: string[];
  snippet: string;
  score: number;
  /** Screenshot URLs served through the authenticated image proxy. */
  images: Array<{ src: string; alt: string }>;
}

export type KbSyncChangeKind = 'added' | 'updated' | 'moved' | 'archived';

export interface KbSyncSummary {
  id?: string;
  status: 'completed' | 'completed_with_errors' | 'failed' | 'dry_run';
  dryRun?: boolean;
  counts?: Partial<Record<KbSyncChangeKind | 'unchanged', number>>;
  remoteArticles?: number;
  completeCrawl?: boolean;
  errors?: string[];
  changes?: Array<{ kind: KbSyncChangeKind; articleId: string; title: string }>;
  index?: { status: string; counts?: Record<string, number>; errors?: unknown[]; reason?: string };
  startedAt?: number;
  finishedAt?: number;
}

export interface KbSyncState {
  running: boolean;
  job: { id: string; dryRun: boolean; phase: string; message: string; done?: number; total?: number; startedAt: number } | null;
  last: KbSyncSummary | null;
}

export interface UploadArticleRef {
  id: string;
  title: string;
  category: string;
}

/** Draft of a manually uploaded PDF, DOCX, CSV or Excel file, from extraction to publication. */
export interface ArticleUpload {
  id: string;
  articleId: string;
  fileName: string;
  kind: 'pdf' | 'docx' | 'csv' | 'xlsx';
  size: number;
  /** Title suggested from the document. */
  title: string;
  /** Extracted body; images are referenced as `images/<articleId>/<name>`. */
  markdown: string;
  images: Array<{ name: string; width: number; height: number }>;
  warnings: string[];
  /** `ocrPages`: pages whose text was recognised from a scan. */
  stats: { pages: number | null; ocrPages: number; words: number; headings: number; tables: number; listItems: number; images: number };
  /** Existing articles with largely the same text. */
  similar: Array<UploadArticleRef & { score: number }>;
  status: 'ready' | 'publishing' | 'published' | 'failed';
  message: string | null;
  error: { code: string; message: string; article: UploadArticleRef | null } | null;
  published: UploadArticleRef | null;
}

export interface UploadError {
  ok: false;
  code: string;
  message: string;
  article?: UploadArticleRef | null;
}

/** Editor revision returned by the protected revision endpoint. */
export interface ArticleRevision {
  articleId: string;
  title: string;
  repoPath: string;
  /** Full Markdown (frontmatter + body). */
  markdown: string;
  frontmatterBlock: string;
  body: string;
  /** Git blob sha of the file at `baseCommitSha`. */
  blobSha: string;
  /** Commit the revision was read from; null when read from the local snapshot. */
  baseCommitSha: string | null;
  baseBranch: string;
  source: 'github' | 'local-snapshot';
  /** True when the GitHub base differs from the deployed snapshot shown to readers. */
  differsFromPublished: boolean;
  writes: WriteAvailability;
}

export interface WriteAvailability {
  enabled: boolean;
  /** Human-readable reason when disabled. */
  reason: string | null;
}

export interface ProposalRequest {
  articleId: string;
  editedMarkdown: string;
  expectedBlobSha: string;
  expectedBaseCommitSha: string;
  changeSummary: string;
  requestId: string;
}

export interface ProposalSuccess {
  ok: true;
  /** 'created' for a new PR; 'existing' when a retry found the earlier proposal. */
  outcome: 'created' | 'existing';
  pullRequest: { number: number; url: string; state: string; draft: boolean };
  branch: string;
  commitSha: string;
  baseBranch: string;
  baseCommitSha: string;
}

export type ProposalErrorCode =
  | 'UNAUTHENTICATED'
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'CONFLICT'
  | 'REQUEST_ID_REUSED'
  | 'INVALID_CONTENT'
  | 'NO_CHANGES'
  | 'INVALID_REQUEST'
  | 'PAYLOAD_TOO_LARGE'
  | 'RATE_LIMITED'
  | 'WRITES_DISABLED'
  | 'UPSTREAM_ERROR'
  | 'UPSTREAM_PERMISSION'
  | 'UPSTREAM_RATE_LIMITED'
  | 'PARTIAL_FAILURE';

export interface ProposalError {
  ok: false;
  code: ProposalErrorCode;
  message: string;
  /** Field-level validation messages. */
  details?: string[];
  /** Fresh upstream revision on CONFLICT. */
  latest?: ArticleRevision;
  /** What was created before the failure (PARTIAL_FAILURE). Retrying is safe. */
  partial?: { branch: string; commitSha: string | null };
  retryable?: boolean;
}

export type ProposalResponse = ProposalSuccess | ProposalError;

export interface ProposalStatus {
  number: number;
  url: string;
  state: 'open' | 'closed';
  merged: boolean;
  draft: boolean;
  branch: string;
  title: string;
  updatedAt: string;
}

export interface PendingProposal {
  articleId: string;
  number: number;
  url: string;
  title: string;
  branch: string;
  updatedAt: string;
}
