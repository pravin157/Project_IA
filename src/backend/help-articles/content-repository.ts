import 'server-only';
import fs from 'node:fs/promises';
import path from 'node:path';
import type {
  ArticleCategory,
  ArticleFolder,
  ArticleSummary,
  ContentIssue,
  HelpArticle,
  SearchResult,
} from '@/types/help-articles';
import { getHelpArticlesConfig } from './config';
import { outlineArticle, parseArticleFile, type ParsedArticle } from './content-parser';
import { createSearchDocument, searchDocuments, type SearchDocument, type SearchOptions } from './search';

/**
 * Typed, read-only repository over the approved help-article snapshot that was
 * deployed with this build (`content/help-articles/` by default). Paths are only
 * ever derived from the directory scan, never from request input.
 */
export interface HelpCorpus {
  contentRoot: string;
  articles: ReadonlyMap<string, ParsedArticle>;
  categories: ArticleCategory[];
  folders: ReadonlyMap<string, ArticleFolder>;
  knownIds: ReadonlySet<string>;
  knownAssets: ReadonlySet<string>;
  issues: ContentIssue[];
  searchDocs: SearchDocument[];
  stats: { articles: number; groups: number; folders: number; excluded: number };
}

export interface SourceFile {
  /** Relative to the content root, forward slashes. */
  relativePath: string;
  raw: string;
}

const IMAGE_FILE = /\.(png|jpe?g|gif|webp|avif)$/i;
const MONTHS = ['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'];

/** Latest "Month YYYY" in a name, as a sortable number (e.g. "Dec 2024 - May 2025" → 2025.04). */
function monthYearValue(name: string): number | null {
  const re = /\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{4})\b/gi;
  let best: number | null = null;
  for (const m of name.matchAll(re)) {
    const value = Number(m[2]) + MONTHS.indexOf(m[1].toLowerCase()) / 100;
    if (best === null || value > best) best = value;
  }
  return best;
}

export function compareFolderNames(a: string, b: string): number {
  const da = monthYearValue(a);
  const db = monthYearValue(b);
  if (da !== null && db !== null && da !== db) return db - da; // newest release notes first
  return a.localeCompare(b, 'en', { numeric: true, sensitivity: 'base' });
}

const byTitle = (a: ArticleSummary, b: ArticleSummary) =>
  a.title.localeCompare(b.title, 'en', { numeric: true, sensitivity: 'base' }) || a.id.localeCompare(b.id);

export function toSummary(article: ParsedArticle | HelpArticle): ArticleSummary {
  const { id, title, group, folder, repoPath, sourceUrl, tags, sourceUpdatedAt } = article;
  return { id, title, group, folder, repoPath, sourceUrl, tags, sourceUpdatedAt };
}

function mostCommon(values: string[]): string {
  const counts = new Map<string, number>();
  for (const v of values) counts.set(v, (counts.get(v) ?? 0) + 1);
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0][0];
}

/** Pure corpus builder (also used by tests and the validation script). */
export function buildCorpus(files: SourceFile[], assetKeys: string[], contentRoot: string, extraIssues: ContentIssue[] = []): HelpCorpus {
  const knownAssets = new Set(assetKeys);
  const issues: ContentIssue[] = [...extraIssues];
  const articles = new Map<string, ParsedArticle>();
  let excluded = 0;

  for (const file of [...files].sort((a, b) => a.relativePath.localeCompare(b.relativePath))) {
    const result = parseArticleFile(file.relativePath, file.raw, contentRoot);
    issues.push(...result.issues);
    if (!result.article) {
      excluded++;
      continue;
    }
    const existing = articles.get(result.article.id);
    if (existing) {
      excluded++;
      issues.push({
        path: file.relativePath,
        message: `Duplicate article_id ${result.article.id} (already used by ${existing.repoPath}); excluded`,
        severity: 'error',
      });
      continue;
    }
    articles.set(result.article.id, result.article);
  }

  const knownIds = new Set(articles.keys());
  for (const article of articles.values()) {
    for (const linked of article.linkedArticleIds) {
      if (!knownIds.has(linked)) {
        issues.push({
          path: article.repoPath,
          message: `Links to article ${linked}, which is not in the corpus (kept as external Freshdesk link)`,
          severity: 'warning',
        });
      }
    }
  }

  // Group → folder hierarchy using the keys derived from directory names.
  const groupMap = new Map<string, { names: string[]; folders: Map<string, { names: string[]; articles: ParsedArticle[] }> }>();
  for (const article of articles.values()) {
    let group = groupMap.get(article.group.key);
    if (!group) {
      group = { names: [], folders: new Map() };
      groupMap.set(article.group.key, group);
    }
    group.names.push(article.groupDisplayName);
    let folder = group.folders.get(article.folder.key);
    if (!folder) {
      folder = { names: [], articles: [] };
      group.folders.set(article.folder.key, folder);
    }
    folder.names.push(article.folderDisplayName);
    folder.articles.push(article);
  }

  const folders = new Map<string, ArticleFolder>();
  const categories: ArticleCategory[] = [];
  for (const [groupKey, group] of groupMap) {
    const groupRef = { key: groupKey, name: mostCommon(group.names) };
    const groupFolders: ArticleFolder[] = [];
    for (const [folderKey, folder] of group.folders) {
      const folderRef = { key: folderKey, name: mostCommon(folder.names) };
      // Normalize display names on every article so the hierarchy is consistent.
      for (const a of folder.articles) {
        a.group = groupRef;
        a.folder = folderRef;
      }
      const summaries = folder.articles.map(toSummary).sort(byTitle);
      const entry: ArticleFolder = { ...folderRef, group: groupRef, articleCount: summaries.length, articles: summaries };
      groupFolders.push(entry);
      folders.set(folderKey, entry);
    }
    groupFolders.sort((a, b) => compareFolderNames(a.name, b.name));
    categories.push({ ...groupRef, articleCount: groupFolders.reduce((n, f) => n + f.articleCount, 0), folders: groupFolders });
  }
  categories.sort((a, b) => b.articleCount - a.articleCount || a.name.localeCompare(b.name));

  const searchDocs = [...articles.values()].map((a) =>
    createSearchDocument(toSummary(a), a.searchHeadings, a.plainText)
  );

  return {
    contentRoot,
    articles,
    categories,
    folders,
    knownIds,
    knownAssets,
    issues,
    searchDocs,
    stats: { articles: articles.size, groups: categories.length, folders: folders.size, excluded },
  };
}

/** Recursively reads Markdown and image files below `rootAbs`, refusing symlinks. */
export async function readContentDirectory(rootAbs: string): Promise<{ files: SourceFile[]; assets: string[]; issues: ContentIssue[] }> {
  const files: SourceFile[] = [];
  const assets: string[] = [];
  const issues: ContentIssue[] = [];
  const reads: Promise<void>[] = [];

  async function walk(dirAbs: string, rel: string[]): Promise<void> {
    const entries = await fs.readdir(dirAbs, { withFileTypes: true });
    for (const entry of entries) {
      const relPath = [...rel, entry.name].join('/');
      if (entry.name.startsWith('.')) continue;
      if (entry.isSymbolicLink()) {
        issues.push({ path: relPath, message: 'Symbolic links are not allowed; skipped', severity: 'error' });
        continue;
      }
      const abs = path.join(dirAbs, entry.name);
      if (entry.isDirectory()) await walk(abs, [...rel, entry.name]);
      else if (entry.isFile() && entry.name.toLowerCase().endsWith('.md')) {
        // Read in parallel: from a synced folder (OneDrive) one file at a time is slow. buildCorpus sorts them.
        reads.push(fs.readFile(abs, 'utf8').then((raw) => void files.push({ relativePath: relPath, raw })));
      } else if (entry.isFile() && IMAGE_FILE.test(entry.name)) {
        assets.push(relPath);
      }
    }
  }

  await walk(rootAbs, []);
  await Promise.all(reads);
  return { files, assets, issues };
}

/** Names, sizes and modification times of the Markdown and image files: changes when any of them changes. */
export async function contentSignature(rootAbs: string): Promise<string> {
  const parts: string[] = [];

  async function walk(dirAbs: string, rel: string): Promise<void> {
    const entries = await fs.readdir(dirAbs, { withFileTypes: true });
    await Promise.all(
      entries.map(async (entry) => {
        if (entry.name.startsWith('.')) return;
        const relPath = rel ? `${rel}/${entry.name}` : entry.name;
        const abs = path.join(dirAbs, entry.name);
        if (entry.isSymbolicLink()) parts.push(`link ${relPath}`);
        else if (entry.isDirectory()) await walk(abs, relPath);
        else if (entry.isFile() && (entry.name.toLowerCase().endsWith('.md') || IMAGE_FILE.test(entry.name))) {
          const stat = await fs.stat(abs);
          parts.push(`${relPath}|${stat.size}|${stat.mtimeMs}`);
        }
      }),
    );
  }

  await walk(rootAbs, '');
  return parts.sort().join('\n');
}

export function contentRootAbsolute(contentRoot: string): string {
  // Not traced by the bundler (it would pull in the whole project); the approved
  // content folder is added explicitly via outputFileTracingIncludes in next.config.ts.
  return path.join(/* turbopackIgnore: true */ process.cwd(), ...contentRoot.split('/'));
}

interface CorpusCache {
  promise: Promise<HelpCorpus> | null;
  /** Development only: the content signature the cached corpus was read for, and the latest check. */
  signature: string | null;
  check: Promise<string | null> | null;
  checkedAt: number;
}

/**
 * Kept on globalThis: a production build gives pages and route handlers their own copy of this
 * module, so a module variable cleared by the sync or upload route would stay stale for the pages.
 */
const corpusCache = ((globalThis as { __helpCorpusCache?: CorpusCache }).__helpCorpusCache ??= {
  promise: null,
  signature: null,
  check: null,
  checkedAt: 0,
});
const DEV_CHECK_MS = 1000;

function loadCorpus(signature: string | null): Promise<HelpCorpus> {
  const { contentRoot } = getHelpArticlesConfig();
  // Set before reading, so requests that arrive meanwhile wait for this read instead of starting another.
  corpusCache.signature = signature;
  const promise: Promise<HelpCorpus> = readContentDirectory(contentRootAbsolute(contentRoot))
    .then(({ files, assets, issues }) => buildCorpus(files, assets, contentRoot, issues))
    .catch((error: unknown) => {
      if (corpusCache.promise === promise) {
        corpusCache.promise = null;
        corpusCache.signature = null;
      }
      throw error;
    });
  corpusCache.promise = promise;
  return promise;
}

/**
 * In development, articles edited on disk show up without a restart: the folder is re-read only when a
 * file was added, removed or changed (checked at most once a second, about 20-40 ms for the whole folder).
 * Reading and parsing everything takes over a second, so it is no longer done on every page load.
 */
async function devCorpus(): Promise<HelpCorpus> {
  const now = Date.now();
  if (!corpusCache.check || now - corpusCache.checkedAt > DEV_CHECK_MS) {
    corpusCache.checkedAt = now;
    corpusCache.check = contentSignature(contentRootAbsolute(getHelpArticlesConfig().contentRoot)).catch(() => null);
  }
  const signature = await corpusCache.check;
  if (corpusCache.promise && signature !== null && signature === corpusCache.signature) return corpusCache.promise;
  return loadCorpus(signature);
}

/** Cached corpus. In development it is re-read when the content folder changes, so edits show up. */
export function getHelpCorpus(): Promise<HelpCorpus> {
  if (process.env.NODE_ENV === 'development') return devCorpus();
  return corpusCache.promise ?? loadCorpus(null);
}

/** Drop the cached corpus so the next request re-reads the content folder (after a Freshdesk sync or an upload). */
export function invalidateHelpCorpus(): void {
  corpusCache.promise = null;
  corpusCache.signature = null;
  corpusCache.check = null;
}

const outlineCache = new Map<string, HelpArticle>();

/** Full article (with anchors and resolved images) for a known id, or null. */
export function articleWithOutline(corpus: HelpCorpus, parsed: ParsedArticle): HelpArticle {
  const cacheKey = `${parsed.id}:${parsed.contentHash}`;
  const cached = outlineCache.get(cacheKey);
  if (cached) return cached;
  const { headings, images } = outlineArticle(parsed, corpus.contentRoot, corpus.knownAssets);
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const { plainText, searchHeadings, linkedArticleIds, groupDisplayName, folderDisplayName, ...rest } = parsed;
  const article: HelpArticle = { ...rest, headings, images };
  if (outlineCache.size > 500) outlineCache.clear();
  outlineCache.set(cacheKey, article);
  return article;
}

export async function getArticle(id: string): Promise<HelpArticle | null> {
  if (typeof id !== 'string' || id.length > 64) return null;
  const corpus = await getHelpCorpus();
  const parsed = corpus.articles.get(id);
  return parsed ? articleWithOutline(corpus, parsed) : null;
}

export async function getAdjacentArticles(article: ArticleSummary): Promise<{ previous: ArticleSummary | null; next: ArticleSummary | null }> {
  const corpus = await getHelpCorpus();
  const folder = corpus.folders.get(article.folder.key);
  if (!folder) return { previous: null, next: null };
  const index = folder.articles.findIndex((a) => a.id === article.id);
  return {
    previous: index > 0 ? folder.articles[index - 1] : null,
    next: index >= 0 && index < folder.articles.length - 1 ? folder.articles[index + 1] : null,
  };
}

export async function searchArticles(query: string, options: SearchOptions = {}): Promise<{ total: number; results: SearchResult[] }> {
  const corpus = await getHelpCorpus();
  return searchDocuments(corpus.searchDocs, query, options);
}
