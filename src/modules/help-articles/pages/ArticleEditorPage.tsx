import { notFound, redirect } from 'next/navigation';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { getHelpCorpus } from '@/backend/help-articles/content-repository';
import { HELP_ARTICLES_BASE_PATH, articleHref } from '@/shared/help-articles/links';
import { AccessDenied } from '../components/AccessDenied';
import { ArticleEditor } from '../components/ArticleEditor';
import { Breadcrumbs } from '../components/Breadcrumbs';
import { pageClass } from '../components/ui';

export default async function ArticleEditorPage({ params }: { params: Promise<{ articleId: string }> }) {
  const actor = await getHelpArticleActor();
  if (!actor) redirect('/login');
  if (!actor.canEdit) return <AccessDenied />;

  const { articleId } = await params;
  const corpus = await getHelpCorpus();
  const article = corpus.articles.get(articleId);
  if (!article) notFound();

  const articleDir = article.repoPath.slice(corpus.contentRoot.length + 1).split('/').slice(0, -1).join('/');

  return (
    <div className={pageClass}>
      <div className="mx-auto w-full max-w-7xl">
        <Breadcrumbs
          items={[
            { label: 'Help Articles', href: HELP_ARTICLES_BASE_PATH },
            { label: 'Manage Articles', href: `${HELP_ARTICLES_BASE_PATH}/manage` },
            { label: article.title, href: articleHref(article.id) },
            { label: 'Edit' },
          ]}
        />
        <header className="mb-6">
          <h1 className="text-2xl font-extrabold tracking-tight text-slate-900 sm:text-3xl">Edit: {article.title}</h1>
          <p className="mt-1 text-sm text-slate-500">
            {article.group.name} › {article.folder.name}
          </p>
        </header>
        <ArticleEditor
          articleId={article.id}
          userId={actor.id}
          title={article.title}
          articleDir={articleDir}
          knownArticleIds={Array.from(corpus.knownIds)}
          knownAssets={Array.from(corpus.knownAssets)}
        />
      </div>
    </div>
  );
}

