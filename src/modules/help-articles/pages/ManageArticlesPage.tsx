import Link from 'next/link';
import { redirect } from 'next/navigation';
import { AlertTriangle, Eye, GitPullRequest, PencilLine, SearchX, Upload } from 'lucide-react';
import type { ArticleSummary, PendingProposal } from '@/types/help-articles';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { writeDisabledReason } from '@/backend/help-articles/config';
import { createDefaultDeps, listPendingProposals } from '@/backend/help-articles/proposal-service';
import { searchDocuments } from '@/backend/help-articles/search';
import { HELP_ARTICLES_BASE_PATH, UPLOAD_ARTICLE_PATH, articleHref, editArticleHref } from '@/shared/help-articles/links';
import { AccessDenied } from '../components/AccessDenied';
import { ArticleSearchBox } from '../components/ArticleSearchBox';
import { FolderFilter } from '../components/FolderFilter';
import { StateMessage } from '../components/StateMessage';
import { buttonPrimary, buttonSmall, cardClass, containerClass, pageClass } from '../components/ui';

type SearchParams = Promise<Record<string, string | string[] | undefined>>;
const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value) ?? '';
const MANAGE_PATH = `${HELP_ARTICLES_BASE_PATH}/manage`;

export default async function ManageArticlesPage({ searchParams }: { searchParams: SearchParams }) {
  const actor = await getHelpArticleActor();
  if (!actor) redirect('/login');
  if (!actor.canEdit) return <AccessDenied />;

  const params = await searchParams;
  const query = first(params.q).slice(0, 200).trim();
  const folderKey = first(params.folder);

  const deps = await createDefaultDeps();
  const { corpus, config } = deps;
  const folder = folderKey ? corpus.folders.get(folderKey) ?? null : null;
  const disabledReason = writeDisabledReason(config);
  const pending = await listPendingProposals(deps);
  const pendingByArticle = new Map<string, PendingProposal[]>();
  for (const p of pending ?? []) pendingByArticle.set(p.articleId, [...(pendingByArticle.get(p.articleId) ?? []), p]);

  let rows: ArticleSummary[];
  if (query) {
    rows = searchDocuments(corpus.searchDocs, query, { folderKey: folder?.key, limit: 500 }).results.map((r) => r.article);
  } else if (folder) {
    rows = folder.articles;
  } else {
    rows = corpus.categories.flatMap((g) => g.folders.flatMap((f) => f.articles));
  }

  const groups = corpus.categories.map((g) => ({
    key: g.key,
    name: g.name,
    folders: g.folders.map((f) => ({ key: f.key, name: f.name, count: f.articleCount })),
  }));

  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <header className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-3xl font-extrabold tracking-tight text-slate-900">Manage Articles</h1>
            <p className="mt-1 max-w-2xl text-sm text-slate-500">
              Propose changes to help articles. Each submission opens a pull request for review; changes are published only after a maintainer merges it and the production deployment succeeds.
            </p>
          </div>
          <Link href={UPLOAD_ARTICLE_PATH} className={`${buttonPrimary} shrink-0`}>
            <Upload className="h-4 w-4" aria-hidden />
            Upload article
          </Link>
        </header>

        {disabledReason && (
          <div className="mb-6 flex gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800" role="status">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" aria-hidden />
            <div>
              <p className="font-semibold">Submitting changes is currently unavailable</p>
              <p className="mt-0.5 text-xs">{disabledReason} You can still edit, preview and review differences.</p>
            </div>
          </div>
        )}

        <div className={`${cardClass} mb-6 flex flex-col gap-3 p-3 sm:flex-row sm:p-4`}>
          <div className="min-w-0 flex-1">
            <ArticleSearchBox initialQuery={query} basePath={MANAGE_PATH} preserve={folder ? { folder: folder.key } : {}} placeholder="Search articles to edit" label="Search articles to manage" />
          </div>
          <FolderFilter basePath={MANAGE_PATH} groups={groups} value={folder?.key ?? ''} query={query} />
        </div>

        <div className={`${cardClass} overflow-hidden`}>
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 text-sm text-slate-600 sm:px-6">
            <p aria-live="polite">
              <span className="font-semibold text-slate-900">{rows.length}</span> {rows.length === 1 ? 'article' : 'articles'}
              {folder && <> in <span className="font-semibold text-slate-900">{folder.name}</span></>}
              {query && <> matching <span className="font-semibold text-slate-900">“{query}”</span></>}
            </p>
            {pending === null && !disabledReason && <p className="text-xs text-slate-500">Review status could not be loaded from GitHub.</p>}
            {pending && pending.length > 0 && (
              <p className="text-xs text-slate-500">{pending.length} pending {pending.length === 1 ? 'proposal' : 'proposals'} awaiting review</p>
            )}
          </div>
          {rows.length === 0 ? (
            <StateMessage
              icon={SearchX}
              title={corpus.stats.articles === 0 ? 'No articles available' : 'No articles match your filters'}
              description={corpus.stats.articles === 0 ? 'The approved article folder is empty.' : 'Try another search term or category.'}
              action={(query || folder) && <Link href={MANAGE_PATH} className={buttonSmall}>Clear filters</Link>}
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-600">
                <thead className="border-b border-slate-200 bg-slate-50 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th scope="col" className="px-4 py-3 sm:px-6">Article</th>
                    <th scope="col" className="hidden px-4 py-3 md:table-cell">Category</th>
                    <th scope="col" className="hidden px-4 py-3 sm:table-cell">Status</th>
                    <th scope="col" className="px-4 py-3 text-right sm:px-6">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {rows.map((article) => {
                    const proposals = pendingByArticle.get(article.id) ?? [];
                    return (
                      <tr key={article.id} className="transition-colors hover:bg-slate-50">
                        <td className="px-4 py-3.5 sm:px-6">
                          <span className="block text-sm font-semibold text-slate-900">{article.title}</span>
                          <span className="mt-0.5 block text-[11px] text-slate-400 md:hidden">{article.folder.name}</span>
                          <span className="mt-1.5 block sm:hidden">
                            <StatusBadges proposals={proposals} />
                          </span>
                        </td>
                        <td className="hidden px-4 py-3.5 md:table-cell">
                          <span className="text-slate-500">{article.group.name} › </span>
                          <span className="font-medium text-slate-700">{article.folder.name}</span>
                        </td>
                        <td className="hidden px-4 py-3.5 sm:table-cell">
                          <StatusBadges proposals={proposals} />
                        </td>
                        <td className="px-4 py-3.5 sm:px-6">
                          <div className="flex justify-end gap-2">
                            <Link href={articleHref(article.id)} className={buttonSmall} aria-label={`View ${article.title}`}>
                              <Eye className="h-3.5 w-3.5" aria-hidden />
                              <span className="hidden sm:inline">View</span>
                            </Link>
                            <Link href={editArticleHref(article.id)} className={buttonSmall} aria-label={`Edit ${article.title}`}>
                              <PencilLine className="h-3.5 w-3.5" aria-hidden />
                              <span className="hidden sm:inline">Edit</span>
                            </Link>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
        <p className="mt-3 text-xs text-slate-500">
          “Published” means the article is part of the version deployed with this portal. Last-modified dates are not tracked in the article files, so none are shown.
        </p>
      </div>
    </div>
  );
}

function StatusBadges({ proposals }: { proposals: PendingProposal[] }) {
  return (
    <>
      <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-bold text-emerald-700">
        Published
      </span>
      {proposals.map((p) => (
        <a
          key={p.number}
          href={p.url}
          target="_blank"
          rel="noopener noreferrer"
          className="ml-1.5 mt-1 inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-bold text-amber-700 hover:underline"
          title={p.title}
        >
          <GitPullRequest className="h-3 w-3" aria-hidden />
          In review #{p.number}
        </a>
      ))}
    </>
  );
}
