import { beforeAll, describe, expect, it } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import type { HelpCorpus } from '@/backend/help-articles/content-repository';
import { articleWithOutline, compareFolderNames } from '@/backend/help-articles/content-repository';
import { outlineArticle } from '@/backend/help-articles/content-parser';
import { loadCorpusFrom } from './support/load-corpus';

describe('approved corpus (content/help-articles)', () => {
  let corpus: HelpCorpus;
  const sourceFiles: string[] = [];

  beforeAll(async () => {
    corpus = await loadCorpusFrom('content/help-articles');
    (function walk(dir: string) {
      for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, e.name);
        if (e.isDirectory()) walk(p);
        else if (e.name.endsWith('.md')) sourceFiles.push(p);
      }
    })(path.resolve('content/help-articles'));
  }, 60_000);

  it('imports every Markdown file with no errors', () => {
    expect(corpus.stats.articles).toBe(sourceFiles.length);
    expect(corpus.stats.excluded).toBe(0);
    expect(corpus.issues.filter((i) => i.severity === 'error')).toEqual([]);
  });

  it('includes every source article in the category tree', () => {
    const fromTree = corpus.categories.reduce((n, g) => n + g.folders.reduce((m, f) => m + f.articles.length, 0), 0);
    expect(fromTree).toBe(sourceFiles.length);
    expect(corpus.categories.map((g) => g.name)).toEqual(['IntoAEC Help', "What's New in IntoAEC", 'General']);
  });

  it('uses ids that match file names, and keeps duplicate titles distinct', () => {
    for (const article of corpus.articles.values()) {
      expect(article.repoPath.endsWith(`-${article.id}.md`)).toBe(true);
      if (article.frontmatter.source === 'manual_upload') expect(article.id).toMatch(/^manual_[0-9a-f]{12}$/);
      else expect(article.sourceUrl).toMatch(/^https:\/\/intoaecorg\.freshdesk\.com\//);
    }
    const titles = [...corpus.articles.values()].map((a) => a.title);
    expect(new Set(titles).size).toBeLessThan(titles.length); // duplicates exist (e.g. "Estimate")
  });

  it('keeps the frontmatter display name for folders whose directory had to be renamed', () => {
    const folder = [...corpus.folders.values()].find((f) => f.key === 'intoaec-help/invite-users-vendors');
    expect(folder?.name).toBe('Invite Users/Vendors');
  });

  it('orders release-note folders newest first', () => {
    const whatsNew = corpus.categories.find((g) => g.name === "What's New in IntoAEC")!;
    expect(whatsNew.folders[0].name).toBe('December 2026');
    expect(whatsNew.folders[whatsNew.folders.length - 1].name).toBe('Dec 2024 - May 2025 Updates');
    expect(compareFolderNames('Lead', 'Estimate')).toBeGreaterThan(0);
  });

  it('every image resolves to an allowed source and every internal link resolves', () => {
    for (const article of corpus.articles.values()) {
      const outline = outlineArticle(article, corpus.contentRoot, corpus.knownAssets);
      // Count Markdown image markers independently, including screenshots wrapped in inline code.
      const sourceImages = [...article.body.matchAll(/!\[[^\]\r\n]*\]\(/g)];
      expect(outline.images, article.repoPath).toHaveLength(sourceImages.length);
      // Scraped articles use Freshdesk image URLs; uploaded ones keep their images next to the article.
      const expected = article.frontmatter.source === 'manual_upload' ? 'local' : 'remote';
      expect(outline.images.every((img) => img.status === expected), article.repoPath).toBe(true);
      for (const issue of outline.issues) {
        expect(issue.message, article.repoPath).toMatch(/^\d+ screenshot\(s\) are wrapped in inline code/);
      }
    }
    expect(corpus.issues.filter((i) => /Links to article/.test(i.message))).toEqual([]);
  }, 120_000);

  it('builds headings with anchor ids for a real article', () => {
    const article = articleWithOutline(corpus, corpus.articles.get('1060000154481')!);
    expect(article.title).toBe('Customize Lead Features');
    expect(article.headings.map((h) => h.id)).toEqual([
      'customizing-crm-features',
      'enabling-required-features',
      'example-use-case',
      'benefits-of-feature-customization',
      'pro-tip',
    ]);
    expect(article.images).toHaveLength(2);
  });
});

describe('fixture corpus edge cases', () => {
  let corpus: HelpCorpus;
  beforeAll(async () => {
    corpus = await loadCorpusFrom('tests/help-articles/fixtures/content', 'content/help-articles');
  });

  it('reports malformed, misplaced and duplicate-id files instead of guessing', () => {
    expect([...corpus.articles.keys()].sort()).toEqual(['1001', '1002', '1003', '1004', '1006']);
    expect(corpus.stats.excluded).toBe(4);
    const messages = corpus.issues.map((i) => `${i.severity}:${i.path}:${i.message}`).join('\n');
    expect(messages).toMatch(/error:Group A\/no-frontmatter\.md:Article must be inside/);
    expect(messages).toMatch(/error:Root Level-1005\.md/);
    expect(messages).toMatch(/error:Group A\/Folder Two\/Duplicate Id-1001\.md:Duplicate article_id 1001/);
    expect(messages).toMatch(/error:Group A\/Folder Two\/Bad Yaml-1007\.md:Invalid YAML/);
    expect(messages).toMatch(/warning:.*Links to article 9999/);
  });

  it('supports Unicode file names, nested folders and duplicate titles', () => {
    const unicode = corpus.articles.get('1003')!;
    expect(unicode.repoPath).toBe('content/help-articles/Group A/Folder One/Ünïcode Fïlé — Guide-1003.md');
    expect(unicode.title).toBe('Ünïcode Guide — Café Setup');
    const nested = corpus.articles.get('1004')!;
    expect(nested.folder).toEqual({ key: 'group-b/sub/deeper', name: 'Sub / Deeper' });
    expect(corpus.articles.get('1001')!.title).toBe(corpus.articles.get('1002')!.title);
    expect(corpus.knownAssets.has('Group A/Folder One/images/shot.png')).toBe(true);
  });

  it('resolves local, missing, traversal and foreign-host images explicitly', () => {
    const article = articleWithOutline(corpus, corpus.articles.get('1003')!);
    expect(article.images.map((i) => [i.status, i.storageKey])).toEqual([
      ['local', 'Group A/Folder One/images/shot.png'],
      ['remote', null],
      ['missing', 'Group A/Folder One/images/missing.png'],
      ['blocked', null],
      ['blocked', null],
    ]);
  });

  it('deduplicates repeated heading anchors', () => {
    const article = articleWithOutline(corpus, corpus.articles.get('1001')!);
    expect(article.headings.map((h) => h.id)).toEqual(['steps', 'steps-2']);
  });
});
