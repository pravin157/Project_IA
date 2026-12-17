import { beforeAll, describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import type { HelpCorpus } from '@/backend/help-articles/content-repository';
import { articleWithOutline } from '@/backend/help-articles/content-repository';
import { MarkdownArticle } from '@/modules/help-articles/components/MarkdownArticle';
import { loadCorpusFrom } from './support/load-corpus';

let fixtures: HelpCorpus;
let real: HelpCorpus;

function render(corpus: HelpCorpus, id: string): string {
  const article = articleWithOutline(corpus, corpus.articles.get(id)!);
  const dir = article.repoPath.slice(corpus.contentRoot.length + 1).split('/').slice(0, -1).join('/');
  return renderToStaticMarkup(
    <MarkdownArticle body={article.body} title={article.title} articleDir={dir} knownArticleIds={corpus.knownIds} knownAssets={corpus.knownAssets} />
  );
}

beforeAll(async () => {
  fixtures = await loadCorpusFrom('tests/help-articles/fixtures/content', 'content/help-articles');
  real = await loadCorpusFrom('content/help-articles');
}, 60_000);

describe('MarkdownArticle', () => {
  it('never renders raw HTML, scripts, event handlers or unsafe URLs', () => {
    const html = render(fixtures, '1006');
    expect(html).not.toMatch(/<script/i);
    expect(html).not.toMatch(/onerror/i);
    expect(html).not.toMatch(/javascript:/i);
    expect(html).not.toMatch(/href="data:/i);
    expect(html).toContain('click'); // link text kept, link removed
  });

  it('renders tables, code, quotes, rules and lists', () => {
    const html = render(fixtures, '1003');
    expect(html).toContain('<table');
    expect(html).toContain('<strong class="font-semibold text-slate-900">Rate</strong>');
    expect(html).toContain('code block &lt;b&gt;not html&lt;/b&gt;');
    expect(html).toContain('<blockquote');
    expect(html).toContain('<hr');
    const list = render(fixtures, '1001');
    expect(list).toContain('<ol');
    expect(list).toContain('<ul');
  });

  it('keeps screenshot order and flags missing/blocked images instead of dropping them', () => {
    const html = render(fixtures, '1003');
    const local = html.indexOf('/api/admin/help-articles/assets/Group%20A/Folder%20One/images/shot.png');
    const remote = html.indexOf('https://s3-ap-south-1.amazonaws.com/ind-cdn.freshdesk.com/');
    const missing = html.indexOf('Image file not found: images/missing.png');
    const traversal = html.indexOf('Image source not allowed: ../../../../secret.png');
    const tracker = html.indexOf('Image source not allowed: https://evil.example.com/pixel.png');
    expect([local, remote, missing, traversal, tracker].every((i) => i > 0)).toBe(true);
    expect(local < remote && remote < missing && missing < traversal && traversal < tracker).toBe(true);
    expect(html).not.toContain('src="https://evil.example.com');
    expect(html).toContain('loading="lazy"');
    expect(html).toContain('alt="Screenshot 2 from “Ünïcode Guide — Café Setup”"');
  });

  it('maps internal Freshdesk and vault links to portal routes and opens others in a new tab', () => {
    const first = render(fixtures, '1001');
    expect(first).toContain('href="/dashboard/help-articles/1003"');
    expect(first).toContain('href="https://intoaecorg.freshdesk.com/en/support/solutions/articles/9999-gone" target="_blank" rel="noopener noreferrer"');
    const unicode = render(fixtures, '1003');
    expect(unicode).toContain('href="/dashboard/help-articles/1001"');
    expect(unicode).toContain('href="https://www.youtube.com/watch?v=abc123XYZ00"');
  });

  it('hides the duplicated leading title and assigns heading anchors matching the outline', () => {
    const html = render(fixtures, '1001');
    expect(html).not.toContain('>Duplicate Title</h');
    expect(html).toContain('id="steps"');
    expect(html).toContain('id="steps-2"');
  });

  it('renders a real long article with every heading anchor from its table of contents', () => {
    for (const id of ['1060000154481', '1060000152018', '1060000155749']) {
      const article = articleWithOutline(real, real.articles.get(id)!);
      const html = render(real, id);
      for (const heading of article.headings) expect(html, `${id} #${heading.id}`).toContain(`id="${heading.id}"`);
      expect((html.match(/<img /g) ?? []).length).toBe(article.images.length);
    }
  });
});
