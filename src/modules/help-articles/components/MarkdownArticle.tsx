// Shared Markdown renderer for the reader (server-rendered) and the editor
// preview (client). No 'use client' directive: it has no state of its own, so
// the reader ships no Markdown JavaScript. Raw HTML is never rendered.
import ReactMarkdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import Link from 'next/link';
import type { Root } from 'mdast';
import { TriangleAlert, ExternalLink, ImageOff, Info, Lightbulb, MessageSquareWarning, OctagonAlert, PlayCircle } from 'lucide-react';
import type { ReactNode } from 'react';
import {
  CALLOUT_TYPES,
  remarkCallouts,
  remarkHeadingIds,
  remarkStripLeadingTitle,
  remarkUnwrapCodeImages,
  remarkVideoEmbeds,
  type CalloutType,
} from '@/shared/help-articles/markdown-ast';
import { resolveLink, safeUrlTransform } from '@/shared/help-articles/links';
import { resolveImageSource } from '@/shared/help-articles/assets';
import { ArticleImage } from './ArticleImage';

export interface MarkdownArticleProps {
  /** Markdown body (frontmatter already removed). */
  body: string;
  title: string;
  /** Directory of the article relative to the content root (for relative images). */
  articleDir: string;
  knownArticleIds: ReadonlySet<string>;
  knownAssets: ReadonlySet<string>;
  /** Highlight unresolved links/images more strongly (editor preview). */
  showIssues?: boolean;
  /** Where local images are served from, when not the published content folder (upload preview). */
  localImageUrl?: (storageKey: string) => string;
}

/** remark plugin: numbers images so generic alt text can say "Screenshot 3". */
function remarkImageIndex() {
  return (tree: Root) => {
    let index = 0;
    const visit = (node: Root | Root['children'][number]) => {
      if (node.type === 'image') {
        index += 1;
        node.data = { ...(node.data ?? {}), hProperties: { ...(node.data?.hProperties ?? {}), 'data-index': index } };
      }
      if ('children' in node) (node.children as Root['children']).forEach(visit);
    };
    visit(tree);
  };
}

/** Drops react-markdown's `node` prop so it is not forwarded to the DOM. */
function omitNode<T extends { node?: unknown }>(props: T): Omit<T, 'node'> {
  const { node, ...rest } = props;
  void node;
  return rest;
}

const headingBase = 'scroll-mt-24 font-bold tracking-tight text-slate-900';

// Colours follow the Freshdesk article callouts (yellow tip, grey note, red warning).
const CALLOUT_STYLES: Record<CalloutType, { box: string; icon: string; Icon: typeof Info; label: string }> = {
  tip: { box: 'border-[#F5C518] bg-[#FFF8E1]', icon: 'text-[#B98900]', Icon: Lightbulb, label: 'Tip' },
  note: { box: 'border-[#9AA3AD] bg-[#F4F5F7]', icon: 'text-slate-500', Icon: Info, label: 'Note' },
  important: { box: 'border-violet-400 bg-violet-50', icon: 'text-violet-600', Icon: MessageSquareWarning, label: 'Important' },
  warning: { box: 'border-[#E57373] bg-[#FDECEA]', icon: 'text-[#C62828]', Icon: TriangleAlert, label: 'Warning' },
  caution: { box: 'border-[#E57373] bg-[#FDECEA]', icon: 'text-[#C62828]', Icon: OctagonAlert, label: 'Caution' },
};

function Callout({ type, children }: { type: CalloutType; children: ReactNode }) {
  const style = CALLOUT_STYLES[type];
  return (
    <div role="note" aria-label={style.label} data-callout={type} className={`my-4 flex gap-3 rounded-r-lg border-l-4 px-4 py-3 ${style.box}`}>
      <style.Icon className={`mt-1 h-4 w-4 shrink-0 ${style.icon}`} aria-hidden />
      <div className="min-w-0 flex-1 text-[15px] leading-7 text-slate-800 [&>*:first-child]:mt-0 [&>*:last-child]:mb-0 [&_p]:my-2 [&_p]:text-slate-800">
        {children}
      </div>
    </div>
  );
}

function VideoEmbed({ embedUrl, watchUrl, label, title }: { embedUrl: string; watchUrl: string; label: string; title: string }) {
  return (
    <figure className="my-6">
      <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-slate-200 bg-slate-900 shadow-sm">
        <iframe
          src={embedUrl}
          title={label || `Video: ${title}`}
          className="absolute inset-0 h-full w-full"
          loading="lazy"
          allow="accelerometer; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share; fullscreen"
          referrerPolicy="strict-origin-when-cross-origin"
          sandbox="allow-scripts allow-same-origin allow-presentation allow-popups allow-popups-to-escape-sandbox"
        />
      </div>
      <figcaption className="mt-2 flex items-center gap-1.5 text-xs text-slate-500">
        <PlayCircle className="h-3.5 w-3.5" aria-hidden />
        {label && <span className="font-medium text-slate-600">{label} ·</span>}
        <a href={watchUrl} target="_blank" rel="noopener noreferrer" className="font-medium text-[#1976D2] hover:underline">
          Open video in a new tab
        </a>
      </figcaption>
    </figure>
  );
}

const prop = (properties: Record<string, unknown> | undefined, name: string): string => {
  const value = properties?.[name];
  return typeof value === 'string' ? value : '';
};

export function MarkdownArticle({ body, title, articleDir, knownArticleIds, knownAssets, showIssues = false, localImageUrl }: MarkdownArticleProps) {
  const issueClass = showIssues ? 'bg-amber-100 text-amber-900 ring-1 ring-amber-300' : '';

  const components: Components = {
    h1: (props) => <h2 {...omitNode(props)} className={`${headingBase} mt-10 mb-3 text-2xl`} />,
    h2: (props) => <h2 {...omitNode(props)} className={`${headingBase} mt-10 mb-3 text-xl`} />,
    h3: (props) => <h3 {...omitNode(props)} className={`${headingBase} mt-8 mb-2 text-lg`} />,
    h4: (props) => <h4 {...omitNode(props)} className={`${headingBase} mt-6 mb-2 text-base`} />,
    h5: (props) => <h5 {...omitNode(props)} className={`${headingBase} mt-6 mb-2 text-sm`} />,
    h6: (props) => <h6 {...omitNode(props)} className={`${headingBase} mt-6 mb-2 text-sm text-slate-700`} />,
    p: (props) => <p {...omitNode(props)} className="my-3 text-[15px] leading-7 text-slate-700" />,
    ul: (props) => <ul {...omitNode(props)} className="my-3 list-disc space-y-1.5 pl-6 text-[15px] leading-7 text-slate-700 marker:text-slate-400 [&_ol]:my-1.5 [&_ul]:my-1.5" />,
    ol: (props) => <ol {...omitNode(props)} className="my-3 list-decimal space-y-1.5 pl-6 text-[15px] leading-7 text-slate-700 marker:font-semibold marker:text-slate-500 [&_ol]:my-1.5 [&_ul]:my-1.5" />,
    li: (props) => <li {...omitNode(props)} className="pl-1 [&>p]:my-1" />,
    strong: (props) => <strong {...omitNode(props)} className="font-semibold text-slate-900" />,
    em: (props) => <em {...omitNode(props)} className="italic" />,
    del: (props) => <del {...omitNode(props)} className="text-slate-500" />,
    blockquote: (props) => (
      <blockquote {...omitNode(props)} className="my-4 rounded-r-lg border-l-4 border-slate-200 bg-slate-50 px-4 py-2 text-slate-600 [&>p]:my-2" />
    ),
    hr: () => <hr className="my-8 border-slate-200" />,
    div: ({ node, children, ...rest }) => {
      const properties = node?.properties as Record<string, unknown> | undefined;
      const embedUrl = prop(properties, 'dataVideoEmbed');
      if (embedUrl) {
        return <VideoEmbed embedUrl={embedUrl} watchUrl={prop(properties, 'dataVideoWatch')} label={prop(properties, 'dataVideoLabel')} title={title} />;
      }
      const callout = prop(properties, 'dataCallout') as CalloutType;
      if ((CALLOUT_TYPES as readonly string[]).includes(callout)) {
        return <Callout type={callout}>{children}</Callout>;
      }
      return <div {...rest}>{children}</div>;
    },
    code: ({ className, ...props }) => (
      <code {...omitNode(props)} className={`${className ?? ''} rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[13px] text-slate-800`} />
    ),
    pre: (props) => (
      <pre {...omitNode(props)} className="my-4 overflow-x-auto rounded-xl bg-slate-900 p-4 text-[13px] leading-6 text-slate-100 [&>code]:bg-transparent [&>code]:p-0 [&>code]:text-slate-100" />
    ),
    table: (props) => (
      <div className="my-5 overflow-x-auto rounded-xl border border-slate-200">
        <table {...omitNode(props)} className="w-full border-collapse text-left text-sm text-slate-700" />
      </div>
    ),
    thead: (props) => <thead {...omitNode(props)} className="bg-slate-50 text-xs font-semibold uppercase tracking-wide text-slate-500" />,
    th: (props) => <th {...omitNode(props)} className="border-b border-slate-200 px-3 py-2.5 align-bottom" />,
    td: (props) => <td {...omitNode(props)} className="border-b border-slate-100 px-3 py-2.5 align-top" />,
    a: ({ href, children }) => {
      const link = resolveLink(href, knownArticleIds);
      const linkClass = 'font-medium text-[#1976D2] underline decoration-[#1976D2]/30 underline-offset-2 transition-colors hover:text-[#1565C0] hover:decoration-[#1565C0] break-words';
      if (link.kind === 'internal') {
        return <Link href={link.href} className={linkClass}>{children}</Link>;
      }
      if (link.kind === 'anchor') {
        return <a href={link.href} className={linkClass}>{children}</a>;
      }
      if (link.kind === 'external') {
        return (
          <a href={link.href} target="_blank" rel="noopener noreferrer" className={linkClass}>
            {link.video && <PlayCircle className="mr-1 inline h-4 w-4 align-[-3px]" aria-hidden />}
            {children}
            <ExternalLink className="ml-0.5 inline h-3 w-3 align-[-1px] opacity-60" aria-label="(opens in a new tab)" />
          </a>
        );
      }
      return (
        <span className={`rounded underline decoration-dotted ${issueClass}`} title={link.reason}>
          {children}
        </span>
      );
    },
    img: ({ node, src, alt }) => {
      const index = Number(node?.properties?.['data-index'] ?? node?.properties?.dataIndex ?? 0);
      const altText = alt?.trim() || `Screenshot${index ? ` ${index}` : ''} from “${title}”`;
      const asset = resolveImageSource(typeof src === 'string' ? src : '', altText, articleDir, knownAssets);
      if ((asset.status === 'remote' || asset.status === 'local') && asset.resolvedUrl) {
        const url = asset.storageKey && localImageUrl ? localImageUrl(asset.storageKey) : asset.resolvedUrl;
        return <ArticleImage src={url} alt={altText} />;
      }
      return (
        <span className={`my-4 flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800 ${showIssues ? 'ring-1 ring-amber-300' : ''}`} role="note">
          <ImageOff className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          <span className="min-w-0 break-all">
            {asset.status === 'missing' ? 'Image file not found' : 'Image source not allowed'}: {asset.originalSrc || '(empty)'}
          </span>
        </span>
      );
    },
  };

  return (
    <div className="min-w-0 break-words">
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkUnwrapCodeImages, remarkCallouts, remarkVideoEmbeds, remarkHeadingIds, [remarkStripLeadingTitle, { title }], remarkImageIndex]}
        urlTransform={safeUrlTransform}
        skipHtml
        components={components}
      >
        {body}
      </ReactMarkdown>
    </div>
  );
}
