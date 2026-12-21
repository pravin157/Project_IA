import Link from 'next/link';
import { notFound, redirect } from 'next/navigation';
import { ArrowLeft, ArrowRight, ExternalLink, PencilLine } from 'lucide-react';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { getAdjacentArticles, getArticle, getHelpCorpus } from '@/backend/help-articles/content-repository';
import { HELP_ARTICLES_BASE_PATH, articleHref, editArticleHref } from '@/shared/help-articles/links';
import { UPLOADED_ARTICLE_ID_RE } from '@/shared/help-articles/upload';
import { Breadcrumbs } from '../components/Breadcrumbs';
import { CopyLinkButton } from '../components/CopyLinkButton';
import { DeleteArticleButton } from '../components/DeleteArticleButton';
import { MarkdownArticle } from '../components/MarkdownArticle';
import { TableOfContents } from '../components/TableOfContents';
import { buttonSmall, cardClass, containerClass, pageClass } from '../components/ui';

type Params = Promise<{ articleId: string }>;

export async function generateHelpArticleMetadata({ params }: { params: Params }) {
  const { articleId } = await params;
  const article = await getArticle(articleId);
  return { title: article ? `${article.title} · Help Articles` : 'Article not found · Help Articles' };
}

export default async function HelpArticleDetailPage({ params }: { params: Params }) {
  const actor = await getHelpArticleActor();
  if (!actor) redirect('/login');

  const { articleId } = await params;
  const article = await getArticle(articleId);
  if (!article) notFound();

  const corpus = await getHelpCorpus();
  const { previous, next } = await getAdjacentArticles(article);
  const articleDir = article.repoPath.slice(corpus.contentRoot.length + 1).split('/').slice(0, -1).join('/');
  const showToc = article.headings.length >= 3;
  const folderHref = `${HELP_ARTICLES_BASE_PATH}?folder=${encodeURIComponent(article.folder.key)}`;

  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <Breadcrumbs
          items={[
            { label: 'Help Articles', href: HELP_ARTICLES_BASE_PATH },
            { label: article.group.name, href: `${HELP_ARTICLES_BASE_PATH}?group=${encodeURIComponent(article.group.key)}` },
            { label: article.folder.name, href: folderHref },
            { label: article.title },
          ]}
        />

        <div className={`grid gap-8 ${showToc ? 'xl:grid-cols-[minmax(0,1fr)_220px]' : ''}`}>
          <article className={`${cardClass} min-w-0 px-5 py-6 sm:px-8 sm:py-8 lg:px-12 lg:py-10`} aria-labelledby="article-title">
            <header className="mb-6 border-b border-slate-100 pb-6">
              <p className="mb-2 text-xs font-semibold text-[#1976D2]">
                <Link href={folderHref} className="hover:underline">{article.folder.name}</Link>
              </p>
              <h1 id="article-title" className="text-2xl font-extrabold tracking-tight text-slate-900 sm:text-3xl">
                {article.title}
              </h1>
              {article.sourceUpdatedAt && (
                <p className="mt-2 text-xs text-slate-500">
                  Updated {new Date(article.sourceUpdatedAt).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })}
                </p>
              )}
              <div className="mt-4 flex flex-wrap gap-2">
                <CopyLinkButton path={articleHref(article.id)} />
                {article.sourceUrl && (
                  <a href={article.sourceUrl} target="_blank" rel="noopener noreferrer" className={buttonSmall}>
                    <ExternalLink className="h-3.5 w-3.5" aria-hidden />
                    View original
                  </a>
                )}
                {actor.canEdit && (
                  <Link href={editArticleHref(article.id)} className={buttonSmall}>
                    <PencilLine className="h-3.5 w-3.5" aria-hidden />
                    Edit article
                  </Link>
                )}
                {actor.canEdit && UPLOADED_ARTICLE_ID_RE.test(article.id) && <DeleteArticleButton articleId={article.id} title={article.title} />}
              </div>
            </header>

            {showToc && (
              <details className="mb-6 rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 xl:hidden">
                <summary className="cursor-pointer text-sm font-semibold text-slate-700">On this page</summary>
                <div className="mt-3">
                  <TableOfContents headings={article.headings} id="toc-mobile" />
                </div>
              </details>
            )}

            <div className="max-w-3xl">
              <MarkdownArticle
                body={article.body}
                title={article.title}
                articleDir={articleDir}
                knownArticleIds={corpus.knownIds}
                knownAssets={corpus.knownAssets}
              />
            </div>

            {(previous || next) && (
              <nav aria-label={`More in ${article.folder.name}`} className="mt-10 grid gap-3 border-t border-slate-100 pt-6 sm:grid-cols-2">
                {previous ? (
                  <Link href={articleHref(previous.id)} className="group rounded-xl border border-slate-200 p-4 transition-colors hover:border-[#1976D2]/40 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40">
                    <span className="flex items-center gap-1 text-xs font-semibold text-slate-500">
                      <ArrowLeft className="h-3.5 w-3.5" aria-hidden /> Previous
                    </span>
                    <span className="mt-1 block text-sm font-semibold text-slate-900 group-hover:text-[#1976D2]">{previous.title}</span>
                  </Link>
                ) : (
                  <span className="hidden sm:block" />
                )}
                {next && (
                  <Link href={articleHref(next.id)} className="group rounded-xl border border-slate-200 p-4 text-right transition-colors hover:border-[#1976D2]/40 hover:bg-slate-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40">
                    <span className="flex items-center justify-end gap-1 text-xs font-semibold text-slate-500">
                      Next <ArrowRight className="h-3.5 w-3.5" aria-hidden />
                    </span>
                    <span className="mt-1 block text-sm font-semibold text-slate-900 group-hover:text-[#1976D2]">{next.title}</span>
                  </Link>
                )}
              </nav>
            )}
          </article>

          {showToc && (
            <aside className="hidden xl:block">
              <div className="custom-scrollbar sticky top-6 max-h-[calc(100vh-3rem)] overflow-y-auto">
                <TableOfContents headings={article.headings} id="toc-desktop" />
              </div>
            </aside>
          )}
        </div>
      </div>
    </div>
  );
}
