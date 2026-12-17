// Markdown AST helpers shared by the renderer (heading anchors) and the server
// (table of contents, search text, validation). Both sides use the same parser
// and slugger so anchors always match.
import { unified } from 'unified';
import remarkParse from 'remark-parse';
import remarkGfm from 'remark-gfm';
import type { Nodes, Root } from 'mdast';
import { createSlugger } from './slug';
import { videoEmbedFor } from './links';

export interface MarkdownOutline {
  headings: Array<{ depth: number; text: string; id: string }>;
  plainText: string;
  images: Array<{ url: string; alt: string }>;
  links: string[];
  hasRawHtml: boolean;
  /** Screenshots that the source wrapped in inline code (scraper artifact). */
  codeWrappedImages: number;
}

const parser = unified().use(remarkParse).use(remarkGfm);

export function parseMarkdown(markdown: string): Root {
  return parser.parse(markdown);
}

/** Visible text of a node (images and raw HTML contribute nothing). */
export function nodeText(node: Nodes): string {
  switch (node.type) {
    case 'text':
    case 'inlineCode':
      return node.value;
    case 'break':
      return ' ';
    case 'image':
    case 'imageReference':
    case 'html':
      return '';
    default:
      return 'children' in node ? (node.children as Nodes[]).map(nodeText).join('') : '';
  }
}

function walk(node: Nodes, visit: (node: Nodes) => void): void {
  visit(node);
  if ('children' in node) for (const child of node.children as Nodes[]) walk(child, visit);
}

const CODE_WRAPPED_IMAGES = /^\s*(?:!\[[^\]\n]*\]\([^)\s]+\)\s*)+$/;
const IMAGE_SYNTAX = /!\[([^\]\n]*)\]\(([^)\s]+)\)/g;

/**
 * remark plugin: the Freshdesk export wrapped some screenshots in inline code
 * (`` `![](url)` ``), which CommonMark shows as literal text. An inline-code span
 * that consists only of image syntax is turned back into images so screenshots
 * keep their position. Any other inline code is left untouched.
 */
export function remarkUnwrapCodeImages() {
  return (tree: Root) => {
    unwrapCodeImages(tree);
  };
}

function unwrapCodeImages(tree: Root): number {
  let count = 0;
  const visit = (node: Nodes) => {
    if (!('children' in node)) return;
    const children = node.children as Nodes[];
    for (let i = 0; i < children.length; i++) {
      const child = children[i];
      if (child.type === 'inlineCode' && CODE_WRAPPED_IMAGES.test(child.value)) {
        const images = Array.from(child.value.matchAll(IMAGE_SYNTAX)).map(
          (m) => ({ type: 'image', url: m[2], alt: m[1], title: null }) as Nodes
        );
        count += images.length;
        children.splice(i, 1, ...images);
        i += images.length - 1;
      } else {
        visit(child);
      }
    }
  };
  visit(tree);
  return count;
}

export const CALLOUT_TYPES = ['note', 'tip', 'important', 'warning', 'caution'] as const;
export type CalloutType = (typeof CALLOUT_TYPES)[number];
const CALLOUT_MARKER = /^\[!(note|tip|important|warning|caution)\][ \t]*(?:\r?\n|$)?/i;

/**
 * remark plugin: GitHub/Obsidian alert syntax.
 *
 *   > [!TIP]
 *   > **Tip:** Double-check the client first.
 *
 * The blockquote becomes `<div data-callout="tip">` (rendered as the coloured
 * Freshdesk-style box) and the marker is removed. Unknown markers and ordinary
 * blockquotes are left untouched.
 */
export function remarkCallouts() {
  return (tree: Root) => {
    transformCallouts(tree);
  };
}

function transformCallouts(tree: Root): void {
  walk(tree, (node) => {
    if (node.type !== 'blockquote') return;
    const first = node.children[0];
    if (first?.type !== 'paragraph') return;
    const lead = first.children[0];
    if (lead?.type !== 'text') return;
    const match = lead.value.match(CALLOUT_MARKER);
    if (!match) return;
    lead.value = lead.value.slice(match[0].length);
    if (!lead.value) {
      first.children.shift();
      if (first.children[0]?.type === 'break') first.children.shift();
    }
    if (first.children.length === 0) node.children.shift();
    const type = match[1].toLowerCase() as CalloutType;
    node.data = { ...(node.data ?? {}), hName: 'div', hProperties: { ...(node.data?.hProperties ?? {}), dataCallout: type } };
  });
}

/**
 * remark plugin: a paragraph that contains nothing but a YouTube, Vimeo or Loom
 * link (a bare URL on its own line, `<url>` or `[text](url)`) becomes an embedded
 * player: `<div data-video-embed="…" data-video-watch="…">`. Links inside running
 * text stay ordinary links.
 */
export function remarkVideoEmbeds() {
  return (tree: Root) => {
    walk(tree, (node) => {
      if (node.type !== 'paragraph') return;
      const meaningful = node.children.filter((c) => !(c.type === 'text' && !c.value.trim()) && c.type !== 'break');
      const only = meaningful[0];
      if (meaningful.length !== 1 || only.type !== 'link') return;
      const video = videoEmbedFor(only.url);
      if (!video) return;
      const label = nodeText(only).trim();
      node.data = {
        ...(node.data ?? {}),
        hName: 'div',
        hProperties: {
          dataVideoEmbed: video.embedUrl,
          dataVideoWatch: video.watchUrl,
          dataVideoProvider: video.provider,
          // Link text, unless it is just the URL again.
          dataVideoLabel: label && !/^https?:\/\//i.test(label) ? label : '',
        },
        hChildren: [],
      };
    });
  };
}

/** remark plugin: assigns deterministic ids to every heading (document order). */
export function remarkHeadingIds() {
  return (tree: Root) => {
    const slug = createSlugger();
    walk(tree, (node) => {
      if (node.type !== 'heading') return;
      const id = slug(nodeText(node));
      const data = node.data ?? {};
      node.data = { ...data, hProperties: { ...(data.hProperties ?? {}), id } };
    });
  };
}

function normalizeTitle(text: string): string {
  return text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}

/**
 * remark plugin: removes a leading H1 identical to the article title, because the
 * page header already shows the title. Rendering-only; the Markdown is untouched.
 */
export function remarkStripLeadingTitle(options: { title?: string } = {}) {
  return (tree: Root) => {
    if (!options.title) return;
    const first = tree.children[0];
    if (first?.type === 'heading' && first.depth === 1 && normalizeTitle(nodeText(first)) === normalizeTitle(options.title)) {
      tree.children.shift();
    }
  };
}

const BLOCK_TYPES = new Set(['paragraph', 'heading', 'tableCell', 'code', 'listItem', 'blockquote']);

export function outlineMarkdown(body: string): MarkdownOutline {
  const tree = parseMarkdown(body);
  const codeWrappedImages = unwrapCodeImages(tree);
  transformCallouts(tree);
  const slug = createSlugger();
  const headings: MarkdownOutline['headings'] = [];
  const images: MarkdownOutline['images'] = [];
  const links: string[] = [];
  const blocks: string[] = [];
  let hasRawHtml = false;

  walk(tree, (node) => {
    if (node.type === 'heading') {
      const text = nodeText(node).trim();
      const id = slug(nodeText(node));
      if (node.depth >= 2 && node.depth <= 3 && text) headings.push({ depth: node.depth, text, id });
    }
    if (node.type === 'image') images.push({ url: node.url, alt: node.alt ?? '' });
    if (node.type === 'link' || node.type === 'definition') links.push(node.url);
    if (node.type === 'html') hasRawHtml = true;
    if (node.type === 'code') blocks.push(node.value);
    else if (BLOCK_TYPES.has(node.type) && node.type !== 'listItem' && node.type !== 'blockquote') {
      blocks.push(nodeText(node));
    }
  });

  const plainText = blocks.join('\n').replace(/[ \t]+/g, ' ').replace(/\n{2,}/g, '\n').trim();
  return { headings, plainText, images, links, hasRawHtml, codeWrappedImages };
}
