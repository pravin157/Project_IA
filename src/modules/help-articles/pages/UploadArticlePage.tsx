import { redirect } from 'next/navigation';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { getHelpCorpus } from '@/backend/help-articles/content-repository';
import { HELP_ARTICLES_BASE_PATH } from '@/shared/help-articles/links';
import { AccessDenied } from '../components/AccessDenied';
import { Breadcrumbs } from '../components/Breadcrumbs';
import { UploadArticleForm } from '../components/UploadArticleForm';
import { containerClass, pageClass } from '../components/ui';

export default async function UploadArticlePage() {
  const actor = await getHelpArticleActor();
  if (!actor) redirect('/login');
  if (!actor.canEdit) return <AccessDenied />;

  const corpus = await getHelpCorpus();
  const groups = corpus.categories.map((group) => ({
    key: group.key,
    name: group.name,
    folders: group.folders.map((folder) => ({
      key: folder.key,
      name: folder.name,
      articles: folder.articles.map(({ id, title }) => ({ id, title })),
    })),
  }));

  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <Breadcrumbs items={[{ label: 'Help Articles', href: HELP_ARTICLES_BASE_PATH }, { label: 'Upload article' }]} />
        <header className="mb-6">
          <h1 className="text-3xl font-extrabold tracking-tight text-slate-900">Upload Article</h1>
          <p className="mt-1 max-w-2xl text-sm text-slate-500">
            Turn a PDF, Word, Excel or CSV file into a help article. You can check the result before it is published to the portal and its search. Nothing is sent to Freshdesk.
          </p>
        </header>
        <UploadArticleForm groups={groups} knownArticleIds={[...corpus.knownIds]} />
      </div>
    </div>
  );
}
