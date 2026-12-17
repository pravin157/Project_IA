import 'server-only';
import { splitFrontmatter } from '@/shared/help-articles/frontmatter';
import { outlineMarkdown } from '@/shared/help-articles/markdown-ast';
import { resolveImageSource } from '@/shared/help-articles/assets';
import { resolveLink } from '@/shared/help-articles/links';
import { parseFrontmatterBlock } from './content-parser';

export const MAX_ARTICLE_BYTES = 200 * 1024;

export interface ContentValidationInput {
  /** Current content of the file on the base branch. */
  base: string;
  /** Proposed full Markdown (frontmatter + body). */
  edited: string;
  /** Directory of the article relative to the content root. */
  articleDir: string;
  knownArticleIds: ReadonlySet<string>;
  knownAssets: ReadonlySet<string>;
}

export interface ContentValidationResult {
  errors: string[];
  warnings: string[];
  /** True when the edit does not change the file (after line-ending normalization). */
  unchanged: boolean;
}

export const normalizeNewlines = (text: string) => text.replace(/\r\n?/g, '\n');

/** Re-applies the base file's line-ending convention to LF-normalized editor text. */
export function applyLineEndings(edited: string, base: string): string {
  const lf = normalizeNewlines(edited);
  return base.includes('\r\n') ? lf.replace(/\n/g, '\r\n') : lf;
}

const DANGEROUS_HTML = /<\s*\/?\s*(script|iframe|object|embed|style|form|input|button|link|meta|base|svg|math)\b/i;
const EVENT_HANDLER = /<[^>]*\son[a-z]+\s*=/i;
const DANGEROUS_PROTOCOL = /\b(javascript|vbscript|data)\s*:/i;
const CONTROL_CHARS = /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/;

export function validateProposedMarkdown(input: ContentValidationInput): ContentValidationResult {
  const errors: string[] = [];
  const warnings: string[] = [];
  const edited = typeof input.edited === 'string' ? input.edited : '';
  const base = normalizeNewlines(input.base);
  const next = normalizeNewlines(edited);
  const unchanged = base === next;

  if (Buffer.byteLength(edited, 'utf8') > MAX_ARTICLE_BYTES) {
    errors.push(`The article is larger than ${Math.round(MAX_ARTICLE_BYTES / 1024)} KB.`);
    return { errors, warnings, unchanged };
  }
  if (CONTROL_CHARS.test(edited)) errors.push('The article contains invalid control characters.');

  const baseSplit = splitFrontmatter(base);
  const nextSplit = splitFrontmatter(next);
  if (baseSplit.frontmatterBlock !== nextSplit.frontmatterBlock) {
    errors.push('Article metadata (frontmatter: ID, title, category, source URL) cannot be changed from the portal.');
  } else if (nextSplit.frontmatterBlock) {
    const { error } = parseFrontmatterBlock(nextSplit.frontmatterBlock);
    if (error) errors.push(error);
  }
  if (!nextSplit.body.trim()) errors.push('The article body cannot be empty.');

  if (DANGEROUS_HTML.test(nextSplit.body) || EVENT_HANDLER.test(nextSplit.body)) {
    errors.push('Scripts, embedded frames, forms and other active HTML are not allowed.');
  }

  const outline = outlineMarkdown(nextSplit.body);
  if (outline.hasRawHtml) warnings.push('Raw HTML is not rendered in Help Articles; it will appear as plain text or be ignored.');

  for (const href of outline.links) {
    if (DANGEROUS_PROTOCOL.test(href.trim().slice(0, 20))) {
      errors.push(`Link uses a blocked protocol: ${href.slice(0, 80)}`);
      continue;
    }
    const link = resolveLink(href, input.knownArticleIds);
    if (link.kind === 'blocked') errors.push(`${link.reason}: ${href.slice(0, 80)}`);
    if (link.kind === 'unresolved') warnings.push(`${link.reason}`);
  }
  for (const image of outline.images) {
    const asset = resolveImageSource(image.url, image.alt, input.articleDir, input.knownAssets);
    if (asset.status === 'blocked') errors.push(`Image source is not allowed: ${image.url.slice(0, 120)}`);
    if (asset.status === 'missing') errors.push(`Image file not found: ${image.url.slice(0, 120)}`);
  }

  return { errors: Array.from(new Set(errors)), warnings: Array.from(new Set(warnings)), unchanged };
}
