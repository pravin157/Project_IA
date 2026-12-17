import 'server-only';
import crypto from 'node:crypto';
import { parse as parseYaml } from 'yaml';
import type { ArticleFrontmatter, ArticleAsset, ArticleHeading, ContentIssue, HelpArticle } from '@/types/help-articles';
import { splitFrontmatter } from '@/shared/help-articles/frontmatter';
import { outlineMarkdown } from '@/shared/help-articles/markdown-ast';
import { quickOutline } from '@/shared/help-articles/plain-text';
import { resolveImageSource } from '@/shared/help-articles/assets';
import { extractArticleIdFromHref } from '@/shared/help-articles/links';
import { slugify } from '@/shared/help-articles/slug';

export const ARTICLE_ID_RE = /^[A-Za-z0-9_-]{1,64}$/;

/**
 * Article metadata and text produced by the fast corpus scan. The full Markdown
 * outline (anchors, images) is computed on demand by `outlineArticle`.
 */
export interface ParsedArticle extends Omit<HelpArticle, 'headings' | 'images'> {
  plainText: string;
  /** Heading texts (approximate) for search scoring only. */
  searchHeadings: string[];
  /** Freshdesk/relative article ids referenced by links (for link checks). */
  linkedArticleIds: string[];
  /** Raw display names from frontmatter used to label groups/folders. */
  groupDisplayName: string;
  folderDisplayName: string;
}

export interface ParseResult {
  article: ParsedArticle | null;
  issues: ContentIssue[];
}

/** Git blob sha1 of a UTF-8 string, identical to `git hash-object`. */
export function gitBlobSha(content: string): string {
  const bytes = Buffer.from(content, 'utf8');
  return crypto.createHash('sha1').update(`blob ${bytes.byteLength}\0`).update(bytes).digest('hex');
}

export function sha256(content: string): string {
  return crypto.createHash('sha256').update(content, 'utf8').digest('hex');
}

export function parseFrontmatterBlock(block: string): { data: ArticleFrontmatter | null; error: string | null } {
  if (!block) return { data: null, error: 'Missing YAML frontmatter' };
  const inner = block.replace(/^---\r?\n/, '').replace(/\r?\n---(?:\r?\n)?$/, '');
  try {
    const data: unknown = parseYaml(inner, { schema: 'core', maxAliasCount: 0 });
    if (!data || typeof data !== 'object' || Array.isArray(data)) return { data: null, error: 'Frontmatter must be a YAML mapping' };
    return { data: data as ArticleFrontmatter, error: null };
  } catch (error: unknown) {
    return { data: null, error: `Invalid YAML frontmatter: ${error instanceof Error ? error.message.split('\n')[0] : 'parse error'}` };
  }
}

function asString(value: unknown): string | null {
  if (typeof value === 'string') return value.trim() || null;
  if (typeof value === 'number' && Number.isFinite(value)) return String(value);
  return null;
}

function verifiedDate(value: unknown): string | null {
  const s = asString(value);
  if (!s || !/^\d{4}-\d{2}-\d{2}/.test(s)) return null;
  const date = new Date(s);
  return Number.isNaN(date.getTime()) ? null : date.toISOString();
}

/**
 * @param relativePath Path relative to the content root, forward slashes,
 *                     `<group>/<folder>[/<subfolder>...]/<file>.md`.
 */
export function parseArticleFile(
  relativePath: string,
  raw: string,
  contentRoot: string
): ParseResult {
  const issues: ContentIssue[] = [];
  const fail = (message: string): ParseResult => ({ article: null, issues: [...issues, { path: relativePath, message, severity: 'error' }] });

  const segments = relativePath.split('/');
  if (segments.length < 3) return fail('Article must be inside <group>/<folder>/');
  if (segments.some((s) => !s || s === '.' || s === '..' || s.startsWith('.'))) return fail('Invalid path segment');

  const markdown = raw.replace(/^\uFEFF/, '');
  const normalized = markdown.replace(/\r\n?/g, '\n');
  const { frontmatterBlock, body } = splitFrontmatter(normalized);
  const { data: frontmatter, error } = parseFrontmatterBlock(frontmatterBlock);
  if (!frontmatter) return fail(error ?? 'Missing frontmatter');

  const id = asString(frontmatter.article_id);
  if (!id || !ARTICLE_ID_RE.test(id)) return fail('Missing or invalid article_id');
  const fileName = segments[segments.length - 1];
  if (!fileName.endsWith(`-${id}.md`)) {
    issues.push({ path: relativePath, message: `File name does not end with -${id}.md`, severity: 'warning' });
  }

  let title = asString(frontmatter.title)?.replace(/\s+/g, ' ');
  if (!title) {
    title = fileName.replace(/\.md$/i, '').replace(new RegExp(`-${id}$`), '');
    issues.push({ path: relativePath, message: 'Missing title; using file name', severity: 'warning' });
  }

  const groupDir = segments[0];
  const folderDirs = segments.slice(1, -1);
  const groupDisplayName = asString(frontmatter.parent_category) ?? groupDir;
  const folderDisplayName = folderDirs.length === 1 ? asString(frontmatter.category) ?? folderDirs[0] : folderDirs.join(' / ');
  const groupKey = slugify(groupDir) || 'group';
  const folderKey = [groupDir, ...folderDirs].map((s) => slugify(s) || 'folder').join('/');

  const quick = quickOutline(body);

  const tags = Array.isArray(frontmatter.tags)
    ? frontmatter.tags.filter((t): t is string => typeof t === 'string' && t.trim().length > 0).map((t) => t.trim())
    : [];

  const linkedArticleIds = Array.from(body.matchAll(/\]\(\s*<?([^)\s>]+)|<(https?:[^>\s]+)>/g))
    .map((m) => extractArticleIdFromHref(m[1] ?? m[2]))
    .filter((v): v is string => !!v);

  const article: ParsedArticle = {
    id,
    title,
    group: { key: groupKey, name: groupDisplayName },
    folder: { key: folderKey, name: folderDisplayName },
    repoPath: `${contentRoot}/${relativePath}`,
    sourceUrl: asString(frontmatter.source_url),
    tags,
    sourceUpdatedAt: verifiedDate(frontmatter.source_updated_at ?? frontmatter.updated_at),
    markdown,
    body,
    frontmatter,
    contentHash: sha256(markdown),
    gitBlobSha: gitBlobSha(markdown),
    // The body usually repeats the title as its H1; keep snippets about the content.
    plainText: quick.plainText.split('\n')[0]?.trim().toLowerCase() === title.toLowerCase()
      ? quick.plainText.split('\n').slice(1).join('\n')
      : quick.plainText,
    searchHeadings: quick.headings,
    linkedArticleIds,
    groupDisplayName,
    folderDisplayName,
  };
  return { article, issues };
}

export interface ArticleOutline {
  headings: ArticleHeading[];
  images: ArticleAsset[];
  issues: ContentIssue[];
}

/** Full CommonMark/GFM outline: anchors identical to the renderer, resolved images. */
export function outlineArticle(article: Pick<ParsedArticle, 'body' | 'repoPath'>, contentRoot: string, knownAssets: ReadonlySet<string>): ArticleOutline {
  const outline = outlineMarkdown(article.body);
  const relative = article.repoPath.slice(contentRoot.length + 1);
  const articleDir = relative.split('/').slice(0, -1).join('/');
  const images = outline.images.map((img) => resolveImageSource(img.url, img.alt, articleDir, knownAssets));
  const issues: ContentIssue[] = [];
  for (const img of images) {
    if (img.status === 'missing') issues.push({ path: article.repoPath, message: `Missing image: ${img.originalSrc}`, severity: 'warning' });
    if (img.status === 'blocked') issues.push({ path: article.repoPath, message: `Image source not allowed: ${img.originalSrc}`, severity: 'warning' });
  }
  if (outline.hasRawHtml) issues.push({ path: article.repoPath, message: 'Raw HTML is not rendered', severity: 'warning' });
  if (outline.codeWrappedImages) {
    issues.push({
      path: article.repoPath,
      message: `${outline.codeWrappedImages} screenshot(s) are wrapped in inline code in the source; rendered as images (consider removing the backticks)`,
      severity: 'warning',
    });
  }
  return { headings: outline.headings, images, issues };
}
