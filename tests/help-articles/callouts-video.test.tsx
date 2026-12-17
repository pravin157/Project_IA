import { beforeAll, describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import type { HelpCorpus } from '@/backend/help-articles/content-repository';
import { articleWithOutline } from '@/backend/help-articles/content-repository';
import { MarkdownArticle } from '@/modules/help-articles/components/MarkdownArticle';
import { videoEmbedFor } from '@/shared/help-articles/links';
import { outlineMarkdown } from '@/shared/help-articles/markdown-ast';
import { quickOutline } from '@/shared/help-articles/plain-text';
import { applyTextEdit, formatMarkdown } from '@/modules/help-articles/lib/markdown-format';
import { loadCorpusFrom } from './support/load-corpus';

const none = new Set<string>();
const md = (body: string) =>
  renderToStaticMarkup(<MarkdownArticle body={body} title="Guide" articleDir="" knownArticleIds={none} knownAssets={none} />);

describe('callouts', () => {
  it('renders GitHub/Obsidian alert syntax as a coloured callout without the marker', () => {
    const html = md('> [!TIP]\n> **Tip:** Double-check the client.\n\n> [!WARNING]\n> **Important:** Cannot be undone.\n\n> [!note]\n> Lower case works.');
    expect(html).toContain('data-callout="tip"');
    expect(html).toContain('data-callout="warning"');
    expect(html).toContain('data-callout="note"');
    expect(html).toContain('role="note"');
    expect(html).toContain('bg-[#FFF8E1]');
    expect(html).toContain('<strong class="font-semibold text-slate-900">Tip:</strong> Double-check the client.');
    expect(html).not.toContain('[!TIP]');
    expect(html).not.toContain('[!WARNING]');
    expect(html).not.toContain('<blockquote');
  });

  it('keeps multi-paragraph and list content inside the callout', () => {
    const html = md('> [!NOTE]\n> First line.\n>\n> * one\n> * two');
    const box = html.slice(html.indexOf('data-callout="note"'));
    expect(box).toContain('First line.');
    expect(box).toContain('<ul');
  });

  it('leaves ordinary blockquotes and unknown markers alone', () => {
    const html = md('> just a quote\n\n> [!BOGUS]\n> text');
    expect(html.match(/<blockquote/g)?.length).toBe(2);
    expect(html).not.toContain('data-callout');
  });

  it('drops the marker from outline/search text', () => {
    expect(outlineMarkdown('> [!TIP]\n> **Tip:** Be careful.').plainText).toBe('Tip: Be careful.');
    expect(quickOutline('> [!TIP]\n> **Tip:** Be careful.').plainText).toBe('Tip: Be careful.');
  });
});

describe('video embeds', () => {
  it('embeds a YouTube link that stands alone on its line, via youtube-nocookie', () => {
    const html = md('**Watch the tutorial video:**\n\nhttps://www.youtube.com/watch?v=wBhJqn7ximI&list=PLYQ1Jyga_l8-i9M_xwOQUrG_DNGnYBU5R');
    expect(html).toContain('<iframe');
    expect(html).toContain('src="https://www.youtube-nocookie.com/embed/wBhJqn7ximI?list=PLYQ1Jyga_l8-i9M_xwOQUrG_DNGnYBU5R&amp;rel=0"');
    expect(html).toContain('loading="lazy"');
    expect(html).toContain('referrerPolicy="strict-origin-when-cross-origin"');
    expect(html).toContain('sandbox=');
    expect(html).toContain('href="https://www.youtube.com/watch?v=wBhJqn7ximI&amp;list=PLYQ1Jyga_l8-i9M_xwOQUrG_DNGnYBU5R"');
  });

  it('also embeds [text](url) and <url> forms but not links inside running text', () => {
    expect(md('[Intro video](https://youtu.be/utkLOFKPLqs)')).toContain('youtube-nocookie.com/embed/utkLOFKPLqs');
    expect(md('<https://www.youtube.com/embed/utkLOFKPLqs?&wmode=opaque>')).toContain('youtube-nocookie.com/embed/utkLOFKPLqs');
    const inline = md('See https://www.youtube.com/watch?v=utkLOFKPLqs for details.');
    expect(inline).not.toContain('<iframe');
    expect(inline).toContain('<a href="https://www.youtube.com/watch?v=utkLOFKPLqs"');
  });

  it('never embeds non-video hosts', () => {
    expect(md('https://evil.example.com/watch?v=utkLOFKPLqs')).not.toContain('<iframe');
  });
});

describe('videoEmbedFor', () => {
  it('rebuilds player URLs from the id only', () => {
    expect(videoEmbedFor('https://www.youtube.com/embed/abc123XYZ_-?autoplay=1&onload=x')?.embedUrl).toBe(
      'https://www.youtube-nocookie.com/embed/abc123XYZ_-?rel=0'
    );
    expect(videoEmbedFor('https://youtube.com/shorts/abc123XYZ_-')?.provider).toBe('youtube');
    expect(videoEmbedFor('https://vimeo.com/123456789')?.embedUrl).toBe('https://player.vimeo.com/video/123456789');
    expect(videoEmbedFor('https://www.loom.com/share/0123456789abcdef')?.embedUrl).toBe('https://www.loom.com/embed/0123456789abcdef');
  });

  it('rejects malformed ids and other hosts', () => {
    expect(videoEmbedFor('https://www.youtube.com/watch?v=<script>')).toBeNull();
    expect(videoEmbedFor('https://www.youtube.com/channel/UC123')).toBeNull();
    expect(videoEmbedFor('javascript:alert(1)')).toBeNull();
    expect(videoEmbedFor('https://youtube.com.evil.example/embed/abc123XYZ')).toBeNull();
  });
});

describe('editor toolbar', () => {
  it('wraps the selected lines in a tip callout', () => {
    const value = 'Intro\n\nRemember this.';
    const edit = formatMarkdown(value, value.indexOf('Remember'), value.length, 'tip');
    expect(applyTextEdit(value, edit)).toBe('Intro\n\n> [!TIP]\n> Remember this.');
  });

  it('inserts a video URL placeholder on its own line', () => {
    const value = 'Watch this:';
    const edit = formatMarkdown(value, value.length, value.length, 'video');
    expect(applyTextEdit(value, edit)).toBe('Watch this:\n\nhttps://www.youtube.com/watch?v=VIDEO_ID');
  });
});

describe('real corpus fidelity with Freshdesk', () => {
  let real: HelpCorpus;
  beforeAll(async () => {
    real = await loadCorpusFrom('content/help-articles');
  }, 60_000);

  const render = (id: string) => {
    const article = articleWithOutline(real, real.articles.get(id)!);
    const dir = article.repoPath.slice(real.contentRoot.length + 1).split('/').slice(0, -1).join('/');
    return renderToStaticMarkup(
      <MarkdownArticle body={article.body} title={article.title} articleDir={dir} knownArticleIds={real.knownIds} knownAssets={real.knownAssets} />
    );
  };

  it('shows the five yellow tips of "Creating a Work Order Manually"', () => {
    expect(render('1060000152488').match(/data-callout="tip"/g)?.length).toBe(5);
  });

  it('embeds tutorial videos instead of a "Media references" link list', () => {
    const id = '1060000151809';
    const videoId = real.articles.get(id)!.body.match(/^https:\/\/www\.youtube\.com\/watch\?v=([\w-]{11})(?=[&\s]|$)/m)?.[1];
    expect(videoId).toBeDefined();
    const html = render(id);
    expect(html).toContain(`youtube-nocookie.com/embed/${videoId}`);
    expect(html).not.toContain('Media references');
  });

  it('has no leftover empty headings or media reference lists', () => {
    for (const article of real.articles.values()) {
      expect(article.body, article.title).not.toMatch(/^\s{0,3}#{1,6}\s*$/m);
      expect(article.body, article.title).not.toContain('Media references:');
    }
  });
});
