'use client';

import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react';
import Link from 'next/link';
import {
  AlertTriangle,
  Bold,
  CheckCircle2,
  ExternalLink,
  GitPullRequest,
  Heading2,
  Heading3,
  ImageIcon,
  Italic,
  Lightbulb,
  Link2,
  List,
  ListOrdered,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  SquarePlay,
} from 'lucide-react';
import type { ArticleRevision, ProposalError, ProposalStatus, ProposalSuccess } from '@/types/help-articles';
import { fetchArticleRevision, fetchProposalStatus, submitArticleProposal } from '@/api/help-articles/helpArticlesApi';
import { diffLines } from '@/shared/help-articles/diff';
import { outlineMarkdown } from '@/shared/help-articles/markdown-ast';
import { resolveImageSource } from '@/shared/help-articles/assets';
import { resolveLink, articleHref } from '@/shared/help-articles/links';
import { applyTextEdit, formatMarkdown, type FormatAction } from '../lib/markdown-format';
import { MarkdownArticle } from './MarkdownArticle';
import { DiffView } from './DiffView';
import { StateMessage } from './StateMessage';
import { buttonPrimary, buttonSecondary, buttonSmall, cardClass } from './ui';

interface ArticleEditorProps {
  articleId: string;
  userId: string;
  title: string;
  articleDir: string;
  knownArticleIds: string[];
  knownAssets: string[];
}

interface StoredDraft {
  body: string;
  baseBlobSha: string;
  savedAt: string;
}

type Tab = 'edit' | 'preview' | 'review';
const SUMMARY_MIN = 10;
const SUMMARY_MAX = 500;

const TOOLBAR: Array<{ action: FormatAction; label: string; icon: typeof Bold; shortcut?: string }> = [
  { action: 'h2', label: 'Heading', icon: Heading2 },
  { action: 'h3', label: 'Subheading', icon: Heading3 },
  { action: 'bold', label: 'Bold', icon: Bold, shortcut: 'Ctrl+B' },
  { action: 'italic', label: 'Italic', icon: Italic, shortcut: 'Ctrl+I' },
  { action: 'ul', label: 'Bulleted list', icon: List },
  { action: 'ol', label: 'Numbered list', icon: ListOrdered },
  { action: 'link', label: 'Link', icon: Link2, shortcut: 'Ctrl+K' },
  { action: 'image', label: 'Image', icon: ImageIcon },
  { action: 'tip', label: 'Tip box', icon: Lightbulb },
  { action: 'video', label: 'Embed video (YouTube link on its own line)', icon: SquarePlay },
];

function draftKey(userId: string, articleId: string) {
  return `intoaec:help-articles:draft:v1:${userId}:${articleId}`;
}

function readDraft(key: string): StoredDraft | null {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredDraft>;
    if (typeof parsed.body !== 'string' || typeof parsed.baseBlobSha !== 'string' || typeof parsed.savedAt !== 'string') return null;
    return parsed as StoredDraft;
  } catch {
    return null;
  }
}

function writeDraft(key: string, draft: StoredDraft | null) {
  try {
    if (draft) window.localStorage.setItem(key, JSON.stringify(draft));
    else window.localStorage.removeItem(key);
  } catch {
    /* storage full or disabled: drafts are best-effort */
  }
}

const formatTime = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });

export function ArticleEditor({ articleId, userId, title, articleDir, knownArticleIds, knownAssets }: ArticleEditorProps) {
  const storageKey = draftKey(userId, articleId);
  const ids = useMemo(() => new Set(knownArticleIds), [knownArticleIds]);
  const assets = useMemo(() => new Set(knownAssets), [knownAssets]);

  const [loadState, setLoadState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [revision, setRevision] = useState<ArticleRevision | null>(null);
  const [body, setBody] = useState('');
  const [pendingDraft, setPendingDraft] = useState<StoredDraft | null>(null);
  const [draftSavedAt, setDraftSavedAt] = useState<string | null>(null);
  const [tab, setTab] = useState<Tab>('edit');
  const [summary, setSummary] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<ProposalError | null>(null);
  const [conflictNotice, setConflictNotice] = useState(false);
  const [success, setSuccess] = useState<ProposalSuccess | null>(null);
  const [status, setStatus] = useState<ProposalStatus | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [requestId, setRequestId] = useState<{ fingerprint: string; id: string } | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const submittingRef = useRef(false);

  const load = useCallback(async () => {
    setLoadState('loading');
    setLoadError(null);
    const result = await fetchArticleRevision(articleId);
    if (!result.ok) {
      setLoadError(result.error.message);
      setLoadState('error');
      return;
    }
    const rev = result.data;
    setRevision(rev);
    setBody(rev.body);
    setSuccess(null);
    setStatus(null);
    setSubmitError(null);
    setConflictNotice(false);
    const draft = readDraft(storageKey);
    setPendingDraft(draft && draft.body !== rev.body ? draft : null);
    if (draft && draft.body === rev.body) writeDraft(storageKey, null);
    setLoadState('ready');
  }, [articleId, storageKey]);

  useEffect(() => {
    // Data fetch on mount; state updates happen after the request resolves.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void load();
  }, [load]);

  const dirty = revision !== null && body !== revision.body;
  const guardActive = dirty && !success;
  const editedMarkdown = revision ? revision.frontmatterBlock + body : '';
  const deferredBody = useDeferredValue(body);

  // Local draft autosave (only after any earlier draft was restored or discarded).
  useEffect(() => {
    if (!revision || pendingDraft || success) return;
    const timer = window.setTimeout(() => {
      if (body === revision.body) {
        writeDraft(storageKey, null);
        return;
      }
      const savedAt = new Date().toISOString();
      writeDraft(storageKey, { body, baseBlobSha: revision.blobSha, savedAt });
      setDraftSavedAt(savedAt);
    }, 800);
    return () => window.clearTimeout(timer);
  }, [body, revision, pendingDraft, success, storageKey]);

  // Warn before leaving with unsaved changes (reloads, tab close and in-app links).
  useEffect(() => {
    if (!guardActive) return;
    const message = 'You have unsubmitted changes. A local draft is kept in this browser, but the changes are not submitted. Leave anyway?';
    const onBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    const onClick = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const anchor = (event.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
      if (!anchor || anchor.target === '_blank' || anchor.hasAttribute('download')) return;
      const url = new URL(anchor.href, window.location.href);
      if (url.origin !== window.location.origin) return;
      if (url.pathname === window.location.pathname && url.hash) return;
      if (!window.confirm(message)) {
        event.preventDefault();
        event.stopPropagation();
      }
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    document.addEventListener('click', onClick, true);
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload);
      document.removeEventListener('click', onClick, true);
    };
  }, [guardActive]);

  const applyFormat = (action: FormatAction) => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    const edit = formatMarkdown(textarea.value, textarea.selectionStart, textarea.selectionEnd, action);
    textarea.focus();
    textarea.setSelectionRange(edit.from, edit.to);
    // execCommand keeps the browser's undo history; fall back to a state update.
    const inserted = typeof document.execCommand === 'function' && document.execCommand('insertText', false, edit.insert);
    if (!inserted) setBody(applyTextEdit(textarea.value, edit));
    requestAnimationFrame(() => textarea.setSelectionRange(edit.selectionStart, edit.selectionEnd));
  };

  const onEditorKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return;
    const key = event.key.toLowerCase();
    const action: FormatAction | null = key === 'b' ? 'bold' : key === 'i' ? 'italic' : key === 'k' ? 'link' : null;
    if (action) {
      event.preventDefault();
      applyFormat(action);
    }
  };

  const saveDraftNow = () => {
    if (!revision) return;
    const savedAt = new Date().toISOString();
    writeDraft(storageKey, { body, baseBlobSha: revision.blobSha, savedAt });
    setDraftSavedAt(savedAt);
  };

  const discard = () => {
    if (!revision) return;
    if (dirty && !window.confirm('Discard all your changes to this article? This also deletes the local draft.')) return;
    setBody(revision.body);
    writeDraft(storageKey, null);
    setDraftSavedAt(null);
    setSubmitError(null);
  };

  const diffStats = useMemo(() => (revision ? diffLines(revision.markdown, editedMarkdown) : { added: 0, removed: 0, lines: [] }), [revision, editedMarkdown]);

  const reviewIssues = useMemo(() => {
    if (tab !== 'review' || !revision) return [] as string[];
    const outline = outlineMarkdown(body);
    const issues: string[] = [];
    for (const image of outline.images) {
      const asset = resolveImageSource(image.url, image.alt, articleDir, assets);
      if (asset.status === 'blocked') issues.push(`Image source not allowed: ${image.url}`);
      if (asset.status === 'missing') issues.push(`Image file not found: ${image.url}`);
    }
    for (const href of outline.links) {
      const link = resolveLink(href, ids);
      if (link.kind === 'blocked' || link.kind === 'unresolved') issues.push(`${link.reason}`);
    }
    if (outline.hasRawHtml) issues.push('Raw HTML is not shown in Help Articles.');
    return Array.from(new Set(issues));
  }, [tab, revision, body, articleDir, assets, ids]);

  const summaryValid = summary.trim().length >= SUMMARY_MIN && summary.trim().length <= SUMMARY_MAX;
  const writes = revision?.writes;
  const canSubmit = !!revision && dirty && summaryValid && !!writes?.enabled && !!revision.baseCommitSha && !submitting && !success && body.trim().length > 0;

  const submit = async () => {
    if (!revision || !revision.baseCommitSha || submittingRef.current || !canSubmit) return;
    submittingRef.current = true;
    setSubmitting(true);
    setSubmitError(null);

    // Reuse the request id for retries of identical content; new content gets a new id.
    const fingerprint = `${revision.blobSha}\n${body}`;
    const id = requestId && requestId.fingerprint === fingerprint ? requestId.id : crypto.randomUUID();
    if (!requestId || requestId.id !== id) setRequestId({ fingerprint, id });

    const result = await submitArticleProposal({
      articleId,
      editedMarkdown,
      expectedBlobSha: revision.blobSha,
      expectedBaseCommitSha: revision.baseCommitSha,
      changeSummary: summary.trim(),
      requestId: id,
    });

    submittingRef.current = false;
    setSubmitting(false);
    if (result.ok) {
      setSuccess(result.data);
      writeDraft(storageKey, null);
      setDraftSavedAt(null);
      return;
    }
    const error = result.error;
    if (error.code === 'CONFLICT' && error.latest) {
      setRevision(error.latest);
      setConflictNotice(true);
      setTab('review');
    }
    setSubmitError(error);
  };

  const refreshStatus = async () => {
    if (!success) return;
    setStatusLoading(true);
    const result = await fetchProposalStatus(success.pullRequest.number);
    setStatusLoading(false);
    if (result.ok) setStatus(result.data);
  };

  /* ───────────── render ───────────── */

  if (loadState === 'loading') {
    return (
      <div className={`${cardClass} flex flex-col items-center gap-4 py-24`} role="status">
        <div className="h-8 w-8 animate-spin rounded-full border-2 border-[#1976D2] border-t-transparent motion-reduce:animate-none" />
        <p className="text-sm text-slate-500">Loading the latest version of the article…</p>
      </div>
    );
  }
  if (loadState === 'error' || !revision) {
    return (
      <div className={cardClass}>
        <StateMessage
          icon={AlertTriangle}
          tone="error"
          title="The article could not be loaded"
          description={loadError ?? 'Unknown error.'}
          action={<button type="button" onClick={() => void load()} className={buttonSecondary}><RefreshCw className="h-4 w-4" aria-hidden />Try again</button>}
        />
      </div>
    );
  }

  const tabButton = (id: Tab, label: string, extra = '') => (
    <button
      key={id}
      type="button"
      role="tab"
      id={`editor-tab-${id}`}
      aria-selected={tab === id}
      aria-controls={`editor-panel-${id}`}
      onClick={() => setTab(id)}
      className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40 ${extra} ${
        tab === id
          ? 'bg-[#1976D2] text-white shadow-sm shadow-[#1976D2]/25'
          : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
      }`}
    >
      {label}
    </button>
  );

  const editorPane = (
    <div className="flex min-w-0 flex-col">
      <div className="flex flex-wrap gap-1 border-b border-slate-100 px-2 py-1.5" role="toolbar" aria-label="Formatting">
        {TOOLBAR.map(({ action, label, icon: Icon, shortcut }) => (
          <button
            key={action}
            type="button"
            onClick={() => applyFormat(action)}
            disabled={!!success}
            className="rounded-md p-2 text-slate-500 transition-colors hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#1976D2]/40 disabled:opacity-40"
            aria-label={shortcut ? `${label} (${shortcut})` : label}
            title={shortcut ? `${label} (${shortcut})` : label}
          >
            <Icon className="h-4 w-4" aria-hidden />
          </button>
        ))}
      </div>
      <label htmlFor="article-markdown" className="sr-only">
        Article content (Markdown)
      </label>
      <textarea
        id="article-markdown"
        ref={textareaRef}
        value={body}
        onChange={(event) => setBody(event.target.value)}
        onKeyDown={onEditorKeyDown}
        readOnly={!!success}
        spellCheck
        className="custom-scrollbar min-h-[60vh] w-full flex-1 resize-y rounded-b-2xl bg-white p-4 font-mono text-[13px] leading-6 text-slate-800 outline-none focus:ring-2 focus:ring-inset focus:ring-[#1976D2]/20"
      />
    </div>
  );

  const previewPane = (
    <div className="custom-scrollbar min-w-0 overflow-y-auto px-5 py-5 sm:px-8 lg:max-h-[calc(60vh+44px)]" aria-label="Preview">
      <h1 className="mb-4 border-b border-slate-100 pb-4 text-2xl font-extrabold tracking-tight text-slate-900">{title}</h1>
      <MarkdownArticle body={deferredBody} title={title} articleDir={articleDir} knownArticleIds={ids} knownAssets={assets} showIssues />
    </div>
  );

  return (
    <div className="space-y-4">
      {/* Status / notices */}
      {!writes?.enabled && writes?.reason && (
        <div className="flex gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800" role="status">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" aria-hidden />
          <div>
            <p className="font-semibold">Submitting is unavailable</p>
            <p className="mt-0.5 text-xs">{writes.reason} You can still edit, preview and review your changes; a local draft is kept in this browser.</p>
          </div>
        </div>
      )}
      {revision.differsFromPublished && revision.source === 'github' && (
        <div className="flex gap-3 rounded-xl border border-sky-200 bg-sky-50 p-4 text-xs text-sky-800" role="status">
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />
          <p>
            The latest version on <strong>{revision.baseBranch}</strong> differs from the published version readers currently see (an approved change may not be deployed yet). You are editing the latest version.
          </p>
        </div>
      )}
      {pendingDraft && (
        <div className="flex flex-col gap-3 rounded-xl border border-[#1976D2]/30 bg-[#1976D2]/5 p-4 text-sm text-slate-700 sm:flex-row sm:items-center sm:justify-between" role="status">
          <p>
            You have an unsubmitted local draft from <strong>{formatTime(pendingDraft.savedAt)}</strong>.
            {pendingDraft.baseBlobSha !== revision.blobSha && <> It was based on an older version of the article — review the differences carefully.</>}
          </p>
          <div className="flex shrink-0 gap-2">
            <button type="button" className={buttonSmall} onClick={() => { setBody(pendingDraft.body); setPendingDraft(null); }}>
              Restore draft
            </button>
            <button type="button" className={buttonSmall} onClick={() => { writeDraft(storageKey, null); setPendingDraft(null); }}>
              Discard draft
            </button>
          </div>
        </div>
      )}
      {conflictNotice && (
        <div className="flex gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-800" role="alert">
          <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" aria-hidden />
          <p>
            Someone changed this article on <strong>{revision.baseBranch}</strong> while you were editing. Your text is kept. The differences below are now against the latest version — anything shown as removed that you did not remove was added by someone else. Adjust your edit before submitting again.
          </p>
        </div>
      )}

      {/* Editor card */}
      <div className={`${cardClass} overflow-hidden`}>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-3 py-2.5 sm:px-4">
          <div role="tablist" aria-label="Editor view" className="flex gap-1">
            {tabButton('edit', 'Edit')}
            {tabButton('preview', 'Preview', 'lg:hidden')}
            {tabButton('review', `Review changes${dirty ? ` (+${diffStats.added} −${diffStats.removed})` : ''}`)}
          </div>
          <p className="text-[11px] text-slate-500" aria-live="polite">
            {success ? 'Submitted for review' : dirty ? (draftSavedAt ? `Unsubmitted changes · draft saved locally ${formatTime(draftSavedAt)}` : 'Unsubmitted changes') : 'No changes'}
          </p>
        </div>

        {tab === 'edit' && (
          <div id="editor-panel-edit" role="tabpanel" aria-labelledby="editor-tab-edit" className="grid lg:grid-cols-2 lg:divide-x lg:divide-slate-100">
            {editorPane}
            <div className="hidden lg:block">{previewPane}</div>
          </div>
        )}
        {tab === 'preview' && (
          <div id="editor-panel-preview" role="tabpanel" aria-labelledby="editor-tab-preview">
            {previewPane}
          </div>
        )}
        {tab === 'review' && (
          <div id="editor-panel-review" role="tabpanel" aria-labelledby="editor-tab-review">
            <DiffView before={revision.markdown} after={editedMarkdown} />
          </div>
        )}
      </div>

      {/* Review & submit */}
      {tab === 'review' && !success && (
        <div className={`${cardClass} space-y-4 p-4 sm:p-6`}>
          {reviewIssues.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800" role="status">
              <p className="mb-1 font-semibold">Check before submitting:</p>
              <ul className="list-disc space-y-0.5 pl-5">
                {reviewIssues.map((issue) => (
                  <li key={issue} className="break-all">{issue}</li>
                ))}
              </ul>
            </div>
          )}
          <div>
            <div className="mb-1.5 flex items-center justify-between gap-2">
              <label htmlFor="change-summary" className="text-sm font-semibold text-slate-900">
                Change summary <span className="font-normal text-slate-500">(required)</span>
              </label>
              <button
                type="button"
                className="text-xs font-semibold text-[#1976D2] hover:underline disabled:text-slate-400 disabled:no-underline"
                disabled={!dirty}
                onClick={() => setSummary(`Update “${title}”: `)}
              >
                Suggest a starting point
              </button>
            </div>
            <textarea
              id="change-summary"
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
              maxLength={SUMMARY_MAX}
              rows={3}
              placeholder="Describe what you changed and why, e.g. “Update the steps for adding a lead to match the new Add button.”"
              aria-describedby="change-summary-help"
              className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 shadow-sm outline-none placeholder:text-slate-400 focus:border-[#1976D2] focus:ring-2 focus:ring-[#1976D2]/20"
            />
            <p id="change-summary-help" className="mt-1 text-xs text-slate-500">
              Reviewers see this in the pull request. {summary.trim().length}/{SUMMARY_MAX} characters, at least {SUMMARY_MIN}.
            </p>
          </div>

          {submitError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800" role="alert">
              <p className="font-semibold">{submitError.code === 'CONFLICT' ? 'The article changed while you were editing' : 'Your changes were not submitted'}</p>
              <p className="mt-0.5 text-xs">
                {submitError.code === 'UNAUTHENTICATED' ? 'Your session expired. Sign in again in a new tab, then retry — your draft is kept in this browser.' : submitError.message}
              </p>
              {submitError.details && submitError.details.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs">
                  {submitError.details.map((d) => (
                    <li key={d} className="break-all">{d}</li>
                  ))}
                </ul>
              )}
              {submitError.partial && (
                <p className="mt-2 text-xs">
                  Review branch <code className="rounded bg-rose-100 px-1">{submitError.partial.branch}</code>
                  {submitError.partial.commitSha && <> (commit <code className="rounded bg-rose-100 px-1">{submitError.partial.commitSha.slice(0, 7)}</code>)</>} exists. Retrying will reuse it and will not create a duplicate.
                </p>
              )}
            </div>
          )}

          <div className="flex flex-col-reverse gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-xs text-slate-500">
              Submitting creates a branch and a pull request on GitHub. Nothing is published until a maintainer merges it and the production deployment succeeds.
            </p>
            <button type="button" onClick={() => void submit()} disabled={!canSubmit} className={`${buttonPrimary} shrink-0`} aria-describedby={!canSubmit ? 'submit-help' : undefined}>
              {submitting ? <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden /> : <GitPullRequest className="h-4 w-4" aria-hidden />}
              {submitting ? 'Creating pull request…' : submitError?.retryable ? 'Retry submission' : 'Submit changes / Create pull request'}
            </button>
          </div>
          {!canSubmit && !submitting && (
            <p id="submit-help" className="text-right text-xs text-slate-500">
              {!writes?.enabled
                ? 'Submitting is unavailable in this environment.'
                : !dirty
                  ? 'Make a change to the article first.'
                  : !summaryValid
                    ? `Add a change summary of at least ${SUMMARY_MIN} characters.`
                    : ''}
            </p>
          )}
        </div>
      )}

      {success && (
        <div className="rounded-2xl border border-emerald-200 bg-emerald-50 p-5 text-sm text-emerald-900" role="status">
          <div className="flex gap-3">
            <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" aria-hidden />
            <div className="min-w-0 space-y-2">
              <p className="font-semibold">
                {success.outcome === 'existing' ? 'This change was already submitted' : 'Pull request opened for review'} — #{success.pullRequest.number}
              </p>
              <p className="text-xs">
                <strong>Not published yet.</strong> The change appears in Help Articles only after a maintainer reviews and merges the pull request and the production deployment succeeds.
              </p>
              <dl className="grid gap-x-4 gap-y-1 text-xs sm:grid-cols-[auto_1fr]">
                <dt className="font-semibold">Status</dt>
                <dd>
                  {status ? (status.merged ? 'Merged (publishes after the production deployment succeeds)' : status.state === 'closed' ? 'Closed without merging' : 'Open — awaiting review') : success.pullRequest.state === 'open' ? 'Open — awaiting review' : success.pullRequest.state}
                </dd>
                <dt className="font-semibold">Branch</dt>
                <dd className="break-all font-mono">{success.branch}</dd>
                <dt className="font-semibold">Commit</dt>
                <dd className="break-all font-mono">{success.commitSha}</dd>
                <dt className="font-semibold">Target</dt>
                <dd className="font-mono">{success.baseBranch}</dd>
              </dl>
              <div className="flex flex-wrap gap-2 pt-1">
                <a href={success.pullRequest.url} target="_blank" rel="noopener noreferrer" className={buttonSmall}>
                  <ExternalLink className="h-3.5 w-3.5" aria-hidden />
                  Open pull request #{success.pullRequest.number}
                </a>
                <button type="button" className={buttonSmall} onClick={() => void refreshStatus()} disabled={statusLoading}>
                  <RefreshCw className={`h-3.5 w-3.5 ${statusLoading ? 'animate-spin motion-reduce:animate-none' : ''}`} aria-hidden />
                  Refresh status
                </button>
                <Link href={articleHref(articleId)} className={buttonSmall}>
                  View published article
                </Link>
                <button type="button" className={buttonSmall} onClick={() => { setSummary(''); setRequestId(null); void load(); }}>
                  Start a new edit
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Secondary actions */}
      {!success && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={saveDraftNow} disabled={!dirty} className={buttonSecondary}>
              <Save className="h-4 w-4" aria-hidden />
              Save draft (this browser)
            </button>
            <button type="button" onClick={discard} disabled={!dirty} className={buttonSecondary}>
              <RotateCcw className="h-4 w-4" aria-hidden />
              Discard changes
            </button>
          </div>
          {tab !== 'review' && (
            <button type="button" onClick={() => setTab('review')} disabled={!dirty} className={buttonPrimary}>
              Review changes
            </button>
          )}
        </div>
      )}

      <details className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs text-slate-600">
        <summary className="cursor-pointer font-semibold text-slate-700">Article metadata (read-only)</summary>
        <dl className="mt-3 grid gap-x-4 gap-y-1 sm:grid-cols-[auto_1fr]">
          <dt className="font-semibold">Article ID</dt>
          <dd className="font-mono">{revision.articleId}</dd>
          <dt className="font-semibold">File</dt>
          <dd className="break-all font-mono">{revision.repoPath}</dd>
          <dt className="font-semibold">Loaded from</dt>
          <dd>
            {revision.source === 'github'
              ? <>GitHub <span className="font-mono">{revision.baseBranch}</span> @ <span className="font-mono">{revision.baseCommitSha?.slice(0, 7)}</span></>
              : 'Deployed snapshot (GitHub unavailable)'}
          </dd>
        </dl>
        <pre className="custom-scrollbar mt-3 overflow-x-auto rounded-lg bg-slate-50 p-3 font-mono text-[11px] text-slate-600">{revision.frontmatterBlock.trim()}</pre>
        <p className="mt-2">The ID, title, category and source URL are kept exactly as they are. Moving, renaming or deleting articles is not available here.</p>
      </details>
    </div>
  );
}
