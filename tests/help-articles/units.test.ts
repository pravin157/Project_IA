import { describe, expect, it } from 'vitest';
import { resolveLink, safeUrlTransform, extractArticleIdFromHref } from '@/shared/help-articles/links';
import { resolveContentPath, resolveImageSource } from '@/shared/help-articles/assets';
import { diffLines, toHunks } from '@/shared/help-articles/diff';
import { createSlugger, slugify } from '@/shared/help-articles/slug';
import { splitFrontmatter } from '@/shared/help-articles/frontmatter';
import { quickOutline } from '@/shared/help-articles/plain-text';
import { outlineMarkdown } from '@/shared/help-articles/markdown-ast';
import { applyTextEdit, formatMarkdown } from '@/modules/help-articles/lib/markdown-format';
import { applyLineEndings, validateProposedMarkdown } from '@/backend/help-articles/content-validation';
import { fold, searchDocuments, createSearchDocument, tokenizeQuery } from '@/backend/help-articles/search';
import type { ArticleSummary } from '@/types/help-articles';

const ids = new Set(['1001', '1060000096765']);

describe('links', () => {
  it('maps Freshdesk and relative vault links to portal routes only when known', () => {
    expect(resolveLink('https://intoaecorg.freshdesk.com/en/support/solutions/articles/1001-x', ids)).toEqual({ kind: 'internal', href: '/dashboard/help-articles/1001', articleId: '1001' });
    expect(resolveLink('https://intoaecorg.freshdesk.com/a/solutions/articles/1060000096765?lang=en', ids).kind).toBe('internal');
    expect(resolveLink('../Lead/Managing Your Leads-1060000096765.md', ids).kind).toBe('internal');
    expect(resolveLink('https://intoaecorg.freshdesk.com/en/support/solutions/articles/5555-x', ids).kind).toBe('external');
    expect(extractArticleIdFromHref('https://evil.com/solutions/articles/1001')).toBeNull();
  });

  it('blocks unsafe protocols and control characters', () => {
    for (const href of ['javascript:alert(1)', 'JaVaScRiPt:alert(1)', 'vbscript:x', 'data:text/html,x', 'file:///C:/x', '//evil.com/x', 'java\u0000script:x']) {
      expect(['blocked', 'unresolved']).toContain(resolveLink(href, ids).kind);
      expect(safeUrlTransform(href)).toBe('');
    }
    expect(safeUrlTransform('https://ok.example/x')).toBe('https://ok.example/x');
    expect(safeUrlTransform('#section')).toBe('#section');
    expect(resolveLink('mailto:help@intoaec.ai', ids).kind).toBe('external');
  });
});

describe('assets', () => {
  it('normalizes relative paths and refuses traversal, absolute and Windows paths', () => {
    expect(resolveContentPath('Group/Folder', 'img/a.png')).toBe('Group/Folder/img/a.png');
    expect(resolveContentPath('Group/Folder', '../Other/a.png')).toBe('Group/Other/a.png');
    expect(resolveContentPath('Group/Folder', '../../../a.png')).toBeNull();
    expect(resolveContentPath('Group/Folder', '/etc/passwd')).toBeNull();
    expect(resolveContentPath('Group/Folder', '..\\..\\a.png')).toBeNull();
  });

  it('only allows https images from the Freshdesk CDN or known local keys', () => {
    const known = new Set(['G/F/a.png']);
    expect(resolveImageSource('https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/x.png', '', 'G/F', known).status).toBe('remote');
    expect(resolveImageSource('http://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/x.png', '', 'G/F', known).status).toBe('blocked');
    expect(resolveImageSource('https://s3-ap-south-1.amazonaws.com/other-bucket/x.png', '', 'G/F', known).status).toBe('blocked');
    expect(resolveImageSource('C:\\Users\\me\\shot.png', '', 'G/F', known).status).toBe('blocked');
    expect(resolveImageSource('file:///C:/shot.png', '', 'G/F', known).status).toBe('blocked');
    expect(resolveImageSource('a.png', '', 'G/F', known)).toMatchObject({ status: 'local', resolvedUrl: '/api/admin/help-articles/assets/G/F/a.png' });
    expect(resolveImageSource('A.PNG', '', 'G/F', known).status).toBe('missing'); // case-sensitive like Linux
    expect(resolveImageSource('evil.svg', '', 'G/F', new Set(['G/F/evil.svg'])).status).toBe('blocked');
  });
});

describe('slugs and frontmatter', () => {
  it('creates stable unique slugs', () => {
    const s = createSlugger();
    expect([s('Pro Tip'), s('Pro Tip'), s('Café & “Quotes”'), s('!!!')]).toEqual(['pro-tip', 'pro-tip-2', 'cafe-quotes', 'section']);
    expect(slugify("What's New in IntoAEC")).toBe('whats-new-in-intoaec');
  });

  it('splits frontmatter exactly', () => {
    expect(splitFrontmatter('---\na: 1\n---\n\n# T\n')).toEqual({ frontmatterBlock: '---\na: 1\n---\n', body: '\n# T\n' });
    expect(splitFrontmatter('# no fm').frontmatterBlock).toBe('');
  });

  it('extracts searchable text without Markdown syntax', () => {
    const { headings, plainText } = quickOutline('# Title\n\n### **Bold head**\n\n- item [link](http://x) ![img](y.png)\n\n| a | b |\n| --- | --- |\n| 1 | 2 |\n');
    expect(headings).toEqual(['Title', 'Bold head']);
    expect(plainText).toContain('item link');
    expect(plainText).not.toContain('y.png');
    expect(plainText).not.toContain('---');
  });
});

describe('code-wrapped screenshots', () => {
  it('turns inline code that only contains image syntax back into images, keeping other code', () => {
    const o = outlineMarkdown('Step `![](https://a/1.png)![x](https://a/2.png)` then `npm run build` and `![not only](https://a/3.png) text`');
    expect(o.images.map((i) => i.url)).toEqual(['https://a/1.png', 'https://a/2.png']);
    expect(o.codeWrappedImages).toBe(2);
    expect(o.plainText).toContain('npm run build');
  });
});

describe('diff', () => {
  it('reports added and removed lines with numbering', () => {
    const d = diffLines('a\nb\nc\n', 'a\nB\nc\nd\n');
    expect(d.added).toBe(2);
    expect(d.removed).toBe(1);
    expect(d.lines.filter((l) => l.type !== 'context').map((l) => `${l.type}:${l.text}`)).toEqual(['remove:b', 'add:B', 'add:d']);
    expect(diffLines('same\n', 'same\n').added).toBe(0);
    expect(diffLines('x\r\ny\r\n', 'x\ny\n').removed).toBe(0);
  });

  it('groups changes into hunks with context', () => {
    const before = Array.from({ length: 30 }, (_, i) => `line ${i}`).join('\n');
    const after = before.replace('line 2', 'LINE 2').replace('line 25', 'LINE 25');
    expect(toHunks(diffLines(before, after).lines, 3)).toHaveLength(2);
  });
});

describe('markdown formatting toolbar', () => {
  const apply = (value: string, s: number, e: number, action: Parameters<typeof formatMarkdown>[3]) => applyTextEdit(value, formatMarkdown(value, s, e, action));
  it('wraps and unwraps inline formatting', () => {
    expect(apply('make bold', 5, 9, 'bold')).toBe('make **bold**');
    expect(apply('make **bold**', 5, 13, 'bold')).toBe('make bold');
    expect(apply('x', 1, 1, 'italic')).toBe('x*italic text*');
  });
  it('prefixes and toggles lines', () => {
    expect(apply('one\ntwo', 0, 7, 'ul')).toBe('- one\n- two');
    expect(apply('- one\n- two', 0, 11, 'ul')).toBe('one\ntwo');
    expect(apply('one\ntwo', 0, 7, 'ol')).toBe('1. one\n2. two');
    expect(apply('### Title', 0, 0, 'h2')).toBe('## Title');
  });
  it('inserts links and images with the URL selected', () => {
    const edit = formatMarkdown('see docs', 4, 8, 'link');
    expect(applyTextEdit('see docs', edit)).toBe('see [docs](https://)');
    expect('see [docs](https://)'.slice(edit.selectionStart, edit.selectionEnd)).toBe('https://');
    expect(apply('', 0, 0, 'image')).toBe('![Describe the screenshot](https://)');
  });
});

describe('content validation', () => {
  const base = "---\narticle_id: '1'\ntitle: T\n---\n\nBody text.\n";
  const v = (edited: string) =>
    validateProposedMarkdown({ base, edited, articleDir: 'G/F', knownArticleIds: ids, knownAssets: new Set(['G/F/ok.png']) });

  it('detects no-ops including line-ending-only changes', () => {
    expect(v(base).unchanged).toBe(true);
    expect(v(base.replace(/\n/g, '\r\n')).unchanged).toBe(true);
  });
  it('accepts a normal edit', () => {
    expect(v(base.replace('Body text.', 'Better body text with ![shot](ok.png).'))).toEqual({ errors: [], warnings: [], unchanged: false });
  });
  it('rejects metadata edits, empty bodies, active HTML, bad links and missing images', () => {
    expect(v(base.replace('title: T', 'title: X')).errors.join()).toMatch(/metadata/);
    expect(v("---\narticle_id: '1'\ntitle: T\n---\n\n   \n").errors.join()).toMatch(/empty/);
    expect(v(base + '<iframe src="x"></iframe>\n').errors.join()).toMatch(/active HTML/);
    expect(v(base + '<a onclick="x">y</a>\n').errors.join()).toMatch(/active HTML/);
    expect(v(base + '[x](vbscript:msgbox)\n').errors.join()).toMatch(/blocked protocol/);
    expect(v(base + '![x](missing.png)\n').errors.join()).toMatch(/not found/);
    expect(v(base + '![x](../../../../etc/x.png)\n').errors.join()).toMatch(/not allowed/);
    expect(v(base + 'bad \u0007 char\n').errors.join()).toMatch(/control characters/);
  });
  it('re-applies CRLF when the base file uses it', () => {
    expect(applyLineEndings('a\nb\n', 'x\r\ny\r\n')).toBe('a\r\nb\r\n');
    expect(applyLineEndings('a\r\nb\n', 'x\ny\n')).toBe('a\nb\n');
  });
});

describe('search', () => {
  const summary = (id: string, title: string, folder = 'Lead'): ArticleSummary => ({
    id,
    title,
    group: { key: 'g', name: 'IntoAEC Help' },
    folder: { key: `g/${folder.toLowerCase()}`, name: folder },
    repoPath: `x/${id}.md`,
    sourceUrl: null,
    tags: [],
    sourceUpdatedAt: null,
  });
  const docs = [
    createSearchDocument(summary('1', 'Lead'), [], 'Overview of the lead module.'),
    createSearchDocument(summary('2', 'Managing Your Leads'), ['Filters'], 'Use filters to find leads quickly.'),
    createSearchDocument(summary('3', 'Invoices', 'Money matters'), ['Payment terms'], 'Create an invoice. Résumé of café payments.'),
  ];

  it('ranks exact titles first and matches body words, headings and folders', () => {
    expect(searchDocuments(docs, 'lead').results.map((r) => r.article.id)).toEqual(['1', '2']);
    expect(searchDocuments(docs, '  LEAD  ').results[0].article.id).toBe('1');
    expect(searchDocuments(docs, 'payment terms').results[0].matchedIn).toContain('heading');
    expect(searchDocuments(docs, 'money').results.map((r) => r.article.id)).toEqual(['3']);
  });
  it('folds case and diacritics and highlights matches in snippets', () => {
    const result = searchDocuments(docs, 'resume cafe').results[0];
    expect(result.article.id).toBe('3');
    expect(result.snippet.filter((p) => p.match).map((p) => p.text)).toEqual(['Résumé', 'café']);
  });
  it('filters by folder, requires all words, and handles empty queries', () => {
    expect(searchDocuments(docs, 'lead', { folderKey: 'g/money matters' }).total).toBe(0);
    expect(searchDocuments(docs, 'lead zebra').total).toBe(0);
    expect(searchDocuments(docs, '   ').total).toBe(0);
    expect(tokenizeQuery('a '.repeat(50)).length).toBeLessThanOrEqual(10);
    expect(fold('Ünïcode’s')).toBe("unicode's");
  });
});
