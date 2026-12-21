import type { ReactNode } from 'react';
import Link from 'next/link';
import { redirect } from 'next/navigation';
import { FolderOpen, PencilLine, SearchX, Sparkles, Upload } from 'lucide-react';
import type { ArticleCategory, ArticleFolder } from '@/types/help-articles';
import { getHelpArticleActor } from '@/backend/help-articles/authorization';
import { getHelpCorpus } from '@/backend/help-articles/content-repository';
import { searchDocuments } from '@/backend/help-articles/search';
import { semanticSearch } from '@/backend/help-articles/semantic-search';
import { HELP_ARTICLES_BASE_PATH, UPLOAD_ARTICLE_PATH, articleHref } from '@/shared/help-articles/links';
import { ArticleSearchBox } from '../components/ArticleSearchBox';
import { CategoryNav } from '../components/CategoryNav';
import { FaqSection } from '../components/FaqSection';
import { ArticleList, SearchResultList } from '../components/ArticleList';
import { Breadcrumbs } from '../components/Breadcrumbs';
import { StateMessage } from '../components/StateMessage';
import { SemanticResultList } from '../components/SemanticResultList';
import { SyncNowButton } from '../components/SyncNowButton';
import { buttonPrimary, buttonSecondary, buttonSmall, cardClass, containerClass, pageClass } from '../components/ui';

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

const first = (value: string | string[] | undefined) => (Array.isArray(value) ? value[0] : value) ?? '';

function FolderCard({ folder }: { folder: ArticleFolder }) {
  return (
    <li className={`${cardClass} flex flex-col p-4 transition-shadow hover:shadow-md`}>
      <Link
        href={`${HELP_ARTICLES_BASE_PATH}?folder=${encodeURIComponent(folder.key)}`}
        className="flex items-start justify-between gap-3 rounded-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40"
      >
        <span className="flex min-w-0 items-center gap-2.5">
          <span className="rounded-lg border border-[#1976D2]/20 bg-[#1976D2]/10 p-2 text-[#1976D2]">
            <FolderOpen className="h-4 w-4" aria-hidden />
          </span>
          <span className="truncate text-sm font-bold text-slate-900 hover:text-[#1976D2]">{folder.name}</span>
        </span>
        <span className="shrink-0 pt-1.5 text-xs font-semibold text-slate-400">
          {folder.articleCount} {folder.articleCount === 1 ? 'article' : 'articles'}
        </span>
      </Link>
      <ul className="mt-3 space-y-1.5 border-t border-slate-100 pt-3">
        {folder.articles.slice(0, 3).map((article) => (
          <li key={article.id} className="truncate text-[13px]">
            <Link href={articleHref(article.id)} className="text-slate-600 hover:text-[#1976D2] hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40">
              {article.title}
            </Link>
          </li>
        ))}
        {folder.articleCount > 3 && (
          <li className="text-[13px]">
            <Link href={`${HELP_ARTICLES_BASE_PATH}?folder=${encodeURIComponent(folder.key)}`} className="font-semibold text-[#1976D2] hover:underline">
              View all {folder.articleCount}
            </Link>
          </li>
        )}
      </ul>
    </li>
  );
}

function GroupSection({ group, headingLevel = 2 }: { group: ArticleCategory; headingLevel?: 2 | 3 }) {
  const Heading = headingLevel === 2 ? 'h2' : 'h3';
  return (
    <section aria-labelledby={`group-${group.key}`} className="mb-10 last:mb-0">
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <Heading id={`group-${group.key}`} className="text-lg font-bold text-slate-900">
          {group.name}
        </Heading>
        <span className="text-xs font-medium text-slate-500">
          {group.articleCount} articles · {group.folders.length} folders
        </span>
      </div>
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {group.folders.map((folder) => (
          <FolderCard key={folder.key} folder={folder} />
        ))}
      </ul>
    </section>
  );
}

export default async function HelpArticlesIndexPage({ searchParams }: { searchParams: SearchParams }) {
  const actor = await getHelpArticleActor();
  if (!actor) redirect('/login');

  const params = await searchParams;
  const query = first(params.q).slice(0, 200);
  const folderKey = first(params.folder) || null;
  const keywordOnly = first(params.mode) === 'keyword';
  const groupKey = first(params.group) || null;

  const corpus = await getHelpCorpus();
  const folder = folderKey ? corpus.folders.get(folderKey) ?? null : null;
  const group = groupKey ? corpus.categories.find((g) => g.key === groupKey) ?? null : null;
  const unknownFilter = (folderKey && !folder) || (groupKey && !group);
  // Smart (meaning-based) search first; keyword search when asked for or when the service is down.
  const smart =
    query.trim() && !keywordOnly && !unknownFilter
      ? await semanticSearch(corpus, query.trim(), { folderKey: folder?.key ?? null, groupKey: folder ? null : group?.key ?? null })
      : null;
  const search =
    query.trim() && (!smart || !smart.ok)
      ? searchDocuments(corpus.searchDocs, query, { folderKey: folder?.key, groupKey: folder ? null : group?.key })
      : null;
  const scopeName = folder?.name ?? group?.name ?? null;
  const preserve: Record<string, string> = folder ? { folder: folder.key } : group ? { group: group.key } : {};
  // Keep keyword mode while the user refines a keyword search.
  const searchBoxPreserve: Record<string, string> = keywordOnly ? { ...preserve, mode: 'keyword' } : preserve;

  const nav = (
    <CategoryNav
      categories={corpus.categories}
      activeFolderKey={folder?.key ?? null}
      activeGroupKey={folder ? folder.group.key : group?.key ?? null}
      totalArticles={corpus.stats.articles}
    />
  );

  let content: ReactNode;
  if (corpus.stats.articles === 0) {
    content = (
      <div className={cardClass}>
        <StateMessage icon={SearchX} title="No help articles are available" description="The approved article folder is empty. Ask a maintainer to import the help articles." />
      </div>
    );
  } else if (unknownFilter) {
    content = (
      <div className={cardClass}>
        <StateMessage
          icon={SearchX}
          title="Category not found"
          description="This category does not exist. It may have been renamed."
          action={<Link href={HELP_ARTICLES_BASE_PATH} className={buttonSecondary}>Browse all categories</Link>}
        />
      </div>
    );
  } else if (smart?.ok) {
    const keywordHref = `${HELP_ARTICLES_BASE_PATH}?${new URLSearchParams({ ...preserve, q: query.trim(), mode: 'keyword' }).toString()}`;
    content = (
      <div className={cardClass}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 sm:px-5">
          <p className="flex items-center gap-1.5 text-sm text-slate-600" aria-live="polite">
            <Sparkles className="h-4 w-4 text-[#1976D2]" aria-hidden />
            <span>
              <span className="font-semibold text-slate-900">Smart search</span> · best matches for{' '}
              <span className="font-semibold text-slate-900">“{query.trim()}”</span>
              {scopeName && <> in <span className="font-semibold text-slate-900">{scopeName}</span></>}
            </span>
          </p>
          <div className="flex gap-2">
            <Link href={keywordHref} className={buttonSmall}>
              Exact keyword search
            </Link>
            <Link href={folder ? `${HELP_ARTICLES_BASE_PATH}?folder=${encodeURIComponent(folder.key)}` : group ? `${HELP_ARTICLES_BASE_PATH}?group=${encodeURIComponent(group.key)}` : HELP_ARTICLES_BASE_PATH} className={buttonSmall}>
              Clear search
            </Link>
          </div>
        </div>
        {smart.results.length > 0 ? (
          <SemanticResultList results={smart.results} />
        ) : (
          <StateMessage icon={SearchX} title="No articles match your search" description="Try describing what you want to do in a few words, or browse the categories." />
        )}
      </div>
    );
  } else if (search) {
    content = (
      <div className={cardClass}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3 sm:px-5">
          <p className="text-sm text-slate-600" aria-live="polite">
            <span className="font-semibold text-slate-900">{search.total}</span> {search.total === 1 ? 'result' : 'results'} for{' '}
            <span className="font-semibold text-slate-900">“{query.trim()}”</span>
            {scopeName && <> in <span className="font-semibold text-slate-900">{scopeName}</span></>}
            {search.total > search.results.length && <> · showing top {search.results.length}</>}
          </p>
          <div className="flex gap-2">
            {scopeName && (
              <Link href={`${HELP_ARTICLES_BASE_PATH}?q=${encodeURIComponent(query.trim())}`} className={buttonSmall}>
                Search all categories
              </Link>
            )}
            <Link href={folder ? `${HELP_ARTICLES_BASE_PATH}?folder=${encodeURIComponent(folder.key)}` : group ? `${HELP_ARTICLES_BASE_PATH}?group=${encodeURIComponent(group.key)}` : HELP_ARTICLES_BASE_PATH} className={buttonSmall}>
              Clear search
            </Link>
          </div>
        </div>
        {smart && !smart.ok && (
          <p className="border-b border-amber-100 bg-amber-50 px-4 py-2 text-xs text-amber-800 sm:px-5">
            Smart search is unavailable ({smart.reason}), so these are keyword matches.
          </p>
        )}
        {search.results.length > 0 ? (
          <SearchResultList results={search.results} />
        ) : (
          <StateMessage
            icon={SearchX}
            title="No articles match your search"
            description="Check the spelling, try fewer or more general words, or browse the categories."
          />
        )}
      </div>
    );
  } else if (folder) {
    content = (
      <>
        <Breadcrumbs
          items={[
            { label: 'Help Articles', href: HELP_ARTICLES_BASE_PATH },
            { label: folder.group.name, href: `${HELP_ARTICLES_BASE_PATH}?group=${encodeURIComponent(folder.group.key)}` },
            { label: folder.name },
          ]}
        />
        <div className={cardClass}>
          <div className="flex items-baseline justify-between gap-3 border-b border-slate-100 px-4 py-4 sm:px-5">
            <h2 className="text-lg font-bold text-slate-900">{folder.name}</h2>
            <span className="text-xs font-medium text-slate-500">
              {folder.articleCount} {folder.articleCount === 1 ? 'article' : 'articles'}
            </span>
          </div>
          <ArticleList articles={folder.articles} />
        </div>
      </>
    );
  } else if (group) {
    content = (
      <>
        <Breadcrumbs items={[{ label: 'Help Articles', href: HELP_ARTICLES_BASE_PATH }, { label: group.name }]} />
        <GroupSection group={group} />
      </>
    );
  } else {
    content = corpus.categories.map((g) => <GroupSection key={g.key} group={g} />);
  }

  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <header className="mb-6 flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <h1 className="text-3xl font-extrabold tracking-tight text-slate-900">Help Articles</h1>
            <p className="mt-1 text-sm text-slate-500">
              IntoAEC product documentation · {corpus.stats.articles} articles in {corpus.stats.folders} folders
            </p>
          </div>
          {actor.canEdit && (
            <div className="flex flex-wrap gap-2">
              <Link href={`${HELP_ARTICLES_BASE_PATH}/manage`} className={buttonSecondary}>
                <PencilLine className="h-4 w-4" aria-hidden />
                Manage articles
              </Link>
              <Link href={UPLOAD_ARTICLE_PATH} className={buttonPrimary}>
                <Upload className="h-4 w-4" aria-hidden />
                Upload article
              </Link>
            </div>
          )}
        </header>

        {actor.canEdit && (
          <div className="mb-6">
            <SyncNowButton />
          </div>
        )}

        <div className={`${cardClass} mb-3 p-3 sm:p-4`}>
          <ArticleSearchBox
            initialQuery={query}
            basePath={HELP_ARTICLES_BASE_PATH}
            preserve={searchBoxPreserve}
            placeholder={scopeName ? `Ask or search in ${scopeName}` : 'Ask a question, e.g. how do I turn a lead into a client?'}
          />
        </div>
        <FaqSection articleIds={corpus.articles} />

        <div className="grid gap-6 lg:grid-cols-[250px_minmax(0,1fr)]">
          <details className={`${cardClass} p-3 lg:hidden`}>
            <summary className="cursor-pointer list-none text-sm font-semibold text-slate-700 [&::-webkit-details-marker]:hidden">
              Browse categories{scopeName ? `: ${scopeName}` : ''}
            </summary>
            <div className="mt-3">{nav}</div>
          </details>
          <aside className="hidden lg:block">
            <div className={`${cardClass} custom-scrollbar sticky top-6 max-h-[calc(100vh-3rem)] overflow-y-auto p-3`}>{nav}</div>
          </aside>
          <div className="min-w-0">{content}</div>
        </div>
      </div>
    </div>
  );
}
