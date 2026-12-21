'use client';

import { memo, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AlertTriangle, CheckCircle2, FileText, FileUp, Loader2, Upload, XCircle } from 'lucide-react';
import type { ArticleUpload, UploadArticleRef, UploadError } from '@/types/help-articles';
import { discardUpload, fetchUpload, publishUpload, uploadArticleFile, uploadImageUrl } from '@/api/help-articles/uploadApi';
import { articleHref, searchHref } from '@/shared/help-articles/links';
import { FOLDER_NAME_MAX, MAX_UPLOAD_BYTES, UPLOAD_ACCEPT, UPLOAD_TITLE_MAX, folderNameProblem, titleKey, uploadFileProblem, uploadTitleProblem } from '@/shared/help-articles/upload';
import { MarkdownArticle } from './MarkdownArticle';
import { buttonPrimary, buttonSecondary, cardClass, inputClass } from './ui';

interface FolderOption {
  key: string;
  name: string;
  articles: Array<{ id: string; title: string }>;
}

interface UploadArticleFormProps {
  groups: Array<{ key: string; name: string; folders: FolderOption[] }>;
  knownArticleIds: string[];
}

const POLL_MS = 1000;
/** Folder menu value for "create a new folder"; real keys are `group/folder` slugs. */
const NEW_FOLDER = '+new';
/** Polls that may fail in a row before the form stops waiting. */
const MAX_POLL_FAILURES = 5;

function formatSize(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const plural = (n: number, word: string) => `${n.toLocaleString('en')} ${word}${n === 1 ? '' : 's'}`;

function Notice({ tone, children }: { tone: 'error' | 'warning'; children: ReactNode }) {
  const error = tone === 'error';
  const Icon = error ? XCircle : AlertTriangle;
  return (
    <div
      role={error ? 'alert' : 'status'}
      className={`flex gap-3 rounded-xl border p-4 text-sm ${error ? 'border-rose-200 bg-rose-50 text-rose-800' : 'border-amber-200 bg-amber-50 text-amber-800'}`}
    >
      <Icon className={`mt-0.5 h-5 w-5 shrink-0 ${error ? 'text-rose-600' : 'text-amber-600'}`} aria-hidden />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function ExistingArticleLink({ article }: { article: UploadArticleRef }) {
  return (
    <Link href={articleHref(article.id)} target="_blank" className="font-semibold underline">
      {article.title}
    </Link>
  );
}

function ErrorNotice({ error }: { error: UploadError }) {
  return (
    <Notice tone="error">
      <p>{error.message}</p>
      {error.code === 'SERVICE_UNAVAILABLE' && (
        <p className="mt-1 text-xs">
          Start it with <code className="font-mono">python -m kb.cli serve-api</code>.
        </p>
      )}
      {error.article && (
        <p className="mt-1 text-xs">
          Open the existing article: <ExistingArticleLink article={error.article} />
        </p>
      )}
    </Notice>
  );
}

/** The extracted document. Polling replaces the draft object every second, but its content never changes. */
const DraftBody = memo(
  function DraftBody({ draft, knownArticleIds }: { draft: ArticleUpload; knownArticleIds: string[] }) {
    return (
      <MarkdownArticle
        body={draft.markdown}
        title={draft.title}
        articleDir=""
        knownArticleIds={new Set(knownArticleIds)}
        knownAssets={new Set(draft.images.map((image) => `images/${draft.articleId}/${image.name}`))}
        localImageUrl={(key) => uploadImageUrl(draft.id, key.split('/').pop() ?? '')}
      />
    );
  },
  (before, after) => before.draft.id === after.draft.id
);

/** Upload → preview → publish. The document is only published after the preview is confirmed. */
export function UploadArticleForm({ groups, knownArticleIds }: UploadArticleFormProps) {
  const router = useRouter();
  const inputRef = useRef<HTMLInputElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [draft, setDraft] = useState<ArticleUpload | null>(null);
  const [title, setTitle] = useState('');
  const [folderKey, setFolderKey] = useState('');
  const [newGroupKey, setNewGroupKey] = useState('');
  const [newFolderName, setNewFolderName] = useState('');
  const [showProblems, setShowProblems] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState<UploadError | null>(null);

  const uploadId = draft?.id;
  const folders = useMemo(() => groups.flatMap((g) => g.folders.map((f) => ({ ...f, group: g.name }))), [groups]);
  const folder = folders.find((f) => f.key === folderKey) ?? null;
  const sameTitle = useMemo(() => {
    const key = titleKey(title);
    if (!key) return null;
    const matches = folders.flatMap((f) => f.articles.filter((a) => titleKey(a.title) === key).map((a) => ({ ...a, folder: f })));
    return matches.find((m) => m.folder.key === folderKey) ?? matches[0] ?? null;
  }, [folders, folderKey, title]);
  const titleProblem = uploadTitleProblem(title);
  const creatingFolder = folderKey === NEW_FOLDER;
  const newGroup = groups.find((g) => g.key === newGroupKey) ?? null;
  const existingFolder = creatingFolder && newGroup ? newGroup.folders.find((f) => titleKey(f.name) === titleKey(newFolderName)) : undefined;
  const newFolderProblem = existingFolder
    ? `“${existingFolder.name}” already exists. Choose it from the folder list.`
    : folderNameProblem(newFolderName);
  const titleTaken = !!sameTitle && sameTitle.folder.key === folderKey;
  const published = draft?.status === 'published' ? draft.published : null;

  useEffect(() => () => abortRef.current?.abort(), []);

  // Follow a running publish job.
  useEffect(() => {
    if (!publishing || !uploadId) return;
    let stopped = false;
    let failures = 0;
    let timer = 0;
    const poll = async () => {
      const result = await fetchUpload(uploadId);
      if (stopped) return;
      if (!result.ok) {
        failures += 1;
        if (result.status === 404 || failures >= MAX_POLL_FAILURES) {
          setPublishing(false);
          setError(result.error);
          return;
        }
      } else {
        failures = 0;
        setDraft(result.data);
        if (result.data.status === 'published') {
          setPublishing(false);
          router.refresh();
          return;
        }
        if (result.data.status !== 'publishing') {
          // 'ready' means the service restarted while publishing.
          setPublishing(false);
          const failed = result.data.error;
          setError({ ok: false, code: failed?.code ?? 'INTERRUPTED', message: failed?.message ?? 'Publishing was interrupted. Try again.', article: failed?.article });
          return;
        }
      }
      timer = window.setTimeout(() => void poll(), POLL_MS);
    };
    timer = window.setTimeout(() => void poll(), POLL_MS);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
  }, [publishing, uploadId, router]);

  const reset = (discard: boolean) => {
    abortRef.current?.abort();
    if (discard && draft) void discardUpload(draft.id);
    setFile(null);
    setDraft(null);
    setTitle('');
    if (creatingFolder) {
      setFolderKey('');
      setNewFolderName('');
    }
    setError(null);
    setShowProblems(false);
    setProgress(null);
    if (inputRef.current) inputRef.current.value = '';
  };

  const start = async (next: File) => {
    setError(null);
    const problem = uploadFileProblem(next.name, next.size);
    if (problem) {
      setError({ ok: false, ...problem });
      if (inputRef.current) inputRef.current.value = '';
      return;
    }
    const controller = new AbortController();
    abortRef.current = controller;
    setFile(next);
    setProgress(0);
    const result = await uploadArticleFile(next, setProgress, controller.signal);
    if (controller.signal.aborted) return;
    setProgress(null);
    if (!result.ok) {
      setFile(null);
      setError(result.error);
      if (inputRef.current) inputRef.current.value = '';
      return;
    }
    setDraft(result.data);
    setTitle(result.data.title);
  };

  const publish = async () => {
    if (!draft) return;
    setShowProblems(true);
    if (titleProblem || titleTaken || (creatingFolder ? !newGroup || newFolderProblem : !folder)) return;
    setError(null);
    setPublishing(true);
    const result = await publishUpload(draft.id, title, creatingFolder ? { newFolder: { groupKey: newGroupKey, name: newFolderName } } : { folderKey });
    if (!result.ok) {
      setPublishing(false);
      setError(result.error);
      return;
    }
    setDraft(result.data);
  };

  const onDrop = (event: DragEvent) => {
    event.preventDefault();
    setDragging(false);
    const dropped = event.dataTransfer.files;
    if (dropped.length > 1) setError({ ok: false, code: 'INVALID_REQUEST', message: 'Upload one document at a time.' });
    else if (dropped[0]) void start(dropped[0]);
  };

  if (published) {
    return (
      <div className={`${cardClass} p-6 sm:p-8`} role="status">
        <div className="flex gap-3">
          <CheckCircle2 className="mt-0.5 h-6 w-6 shrink-0 text-emerald-600" aria-hidden />
          <div className="min-w-0">
            <h2 className="text-lg font-bold text-slate-900">Article published</h2>
            <p className="mt-1 text-sm text-slate-600">
              “{published.title}” is in {published.category} and can be found in search.
            </p>
            <div className="mt-5 flex flex-wrap gap-2">
              <Link href={articleHref(published.id)} className={buttonPrimary}>
                View article
              </Link>
              <Link href={searchHref(published.title)} className={buttonSecondary}>
                Find it in search
              </Link>
              <button type="button" className={buttonSecondary} onClick={() => reset(false)}>
                Upload another
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (!draft) {
    const percent = progress === null ? null : Math.round(progress * 100);
    return (
      <div className="space-y-4">
        {error && <ErrorNotice error={error} />}
        <div
          onDragOver={(event) => {
            event.preventDefault();
            if (!file) setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={file ? (event) => event.preventDefault() : onDrop}
          className={`${cardClass} border-dashed px-6 py-14 text-center transition-colors ${dragging ? 'border-[#1976D2] bg-[#1976D2]/5' : ''}`}
        >
          {file && percent !== null ? (
            <div className="mx-auto max-w-md" aria-live="polite">
              <Loader2 className="mx-auto h-8 w-8 animate-spin text-[#1976D2] motion-reduce:animate-none" aria-hidden />
              <p className="mt-4 truncate text-sm font-semibold text-slate-900">{file.name}</p>
              <p className="mt-1 text-xs text-slate-500">
                {percent < 100 ? `Uploading ${percent}% of ${formatSize(file.size)}` : 'Reading the document. Long or scanned documents can take a few minutes.'}
              </p>
              <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-label="Upload progress" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
                <div className={`h-full rounded-full bg-[#1976D2] transition-all ${percent === 100 ? 'animate-pulse motion-reduce:animate-none' : ''}`} style={{ width: `${percent}%` }} />
              </div>
              <button type="button" className={`${buttonSecondary} mt-5`} onClick={() => reset(false)}>
                Cancel
              </button>
            </div>
          ) : (
            <>
              <FileUp className="mx-auto h-9 w-9 text-slate-400" aria-hidden />
              <p className="mt-4 text-sm font-semibold text-slate-900">Drop a PDF, Word, Excel or CSV file here</p>
              <p className="mt-1 text-xs text-slate-500">
                Up to {MAX_UPLOAD_BYTES / 1024 / 1024} MB. Text in scanned PDF pages is recognised automatically.
              </p>
              <button type="button" className={`${buttonPrimary} mt-5`} onClick={() => inputRef.current?.click()}>
                <Upload className="h-4 w-4" aria-hidden />
                Choose file
              </button>
            </>
          )}
          <input
            ref={inputRef}
            type="file"
            accept={UPLOAD_ACCEPT}
            className="sr-only"
            aria-label="Choose a PDF, Word, Excel or CSV file"
            tabIndex={-1}
            onChange={(event) => {
              const chosen = event.target.files?.[0];
              if (chosen) void start(chosen);
            }}
          />
        </div>
      </div>
    );
  }

  const { stats } = draft;
  const facts = [
    stats.pages ? plural(stats.pages, 'page') : null,
    stats.ocrPages ? `${stats.ocrPages.toLocaleString('en')} read from a scan` : null,
    plural(stats.words, 'word'),
    stats.headings ? plural(stats.headings, 'heading') : null,
    stats.images ? plural(stats.images, 'image') : null,
    stats.tables ? plural(stats.tables, 'table') : null,
  ].filter(Boolean);

  return (
    <div className="space-y-6">
      <form
        className={`${cardClass} p-4 sm:p-6`}
        onSubmit={(event) => {
          event.preventDefault();
          void publish();
        }}
      >
        <div className="mb-5 flex items-start gap-3 border-b border-slate-100 pb-5">
          <FileText className="mt-0.5 h-5 w-5 shrink-0 text-[#1976D2]" aria-hidden />
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-slate-900">{draft.fileName}</p>
            <p className="mt-0.5 text-xs text-slate-500">
              {formatSize(draft.size)} · {facts.join(' · ')}
            </p>
          </div>
        </div>
        <fieldset disabled={publishing} className="grid min-w-0 gap-5 sm:grid-cols-2">
          <div>
            <label htmlFor="upload-title" className="mb-1.5 block text-sm font-semibold text-slate-700">
              Article title
            </label>
            <input
              id="upload-title"
              value={title}
              maxLength={UPLOAD_TITLE_MAX}
              onChange={(event) => setTitle(event.target.value)}
              aria-invalid={(showProblems && !!titleProblem) || titleTaken}
              aria-describedby="upload-title-note"
              className={inputClass}
            />
            <p id="upload-title-note" className={`mt-1.5 text-xs ${(showProblems && titleProblem) || titleTaken ? 'text-rose-700' : 'text-amber-700'}`} aria-live="polite">
              {showProblems && titleProblem
                ? titleProblem
                : titleTaken
                  ? 'This folder already has an article with this title. Change the title or folder.'
                  : sameTitle && `An article with this title already exists in ${sameTitle.folder.name}.`}
            </p>
          </div>
          <div>
            <label htmlFor="upload-folder" className="mb-1.5 block text-sm font-semibold text-slate-700">
              Folder
            </label>
            <select
              id="upload-folder"
              value={folderKey}
              onChange={(event) => setFolderKey(event.target.value)}
              aria-invalid={showProblems && !folder && !creatingFolder}
              aria-describedby="upload-folder-note"
              className={inputClass}
            >
              <option value="">Choose a folder</option>
              <option value={NEW_FOLDER}>+ Create a new folder</option>
              {groups.map((group) => (
                <optgroup key={group.key} label={group.name}>
                  {group.folders.map((f) => (
                    <option key={f.key} value={f.key}>
                      {f.name}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            <p id="upload-folder-note" className="mt-1.5 text-xs text-rose-700" aria-live="polite">
              {showProblems && !folder && !creatingFolder && 'Choose the folder this article belongs to.'}
            </p>
          </div>
          {creatingFolder && (
            <>
              <div>
                <label htmlFor="upload-new-folder" className="mb-1.5 block text-sm font-semibold text-slate-700">
                  New folder name
                </label>
                <input
                  id="upload-new-folder"
                  value={newFolderName}
                  maxLength={FOLDER_NAME_MAX}
                  onChange={(event) => setNewFolderName(event.target.value)}
                  aria-invalid={!!existingFolder || (showProblems && !!newFolderProblem)}
                  aria-describedby="upload-new-folder-note"
                  className={inputClass}
                />
                <p id="upload-new-folder-note" className="mt-1.5 text-xs text-rose-700" aria-live="polite">
                  {(existingFolder || showProblems) && newFolderProblem}
                </p>
              </div>
              <div>
                <label htmlFor="upload-new-group" className="mb-1.5 block text-sm font-semibold text-slate-700">
                  Create it in
                </label>
                <select
                  id="upload-new-group"
                  value={newGroupKey}
                  onChange={(event) => setNewGroupKey(event.target.value)}
                  aria-invalid={showProblems && !newGroup}
                  aria-describedby="upload-new-group-note"
                  className={inputClass}
                >
                  <option value="">Choose a section</option>
                  {groups.map((group) => (
                    <option key={group.key} value={group.key}>
                      {group.name}
                    </option>
                  ))}
                </select>
                <p id="upload-new-group-note" className="mt-1.5 text-xs text-rose-700" aria-live="polite">
                  {showProblems && !newGroup && 'Choose the section for the new folder.'}
                </p>
              </div>
            </>
          )}
        </fieldset>

        {error && (
          <div className="mt-4">
            <ErrorNotice error={error} />
          </div>
        )}

        <div className="mt-5 flex flex-wrap items-center gap-2">
          <button type="submit" className={buttonPrimary} disabled={publishing}>
            {publishing ? <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden /> : <Upload className="h-4 w-4" aria-hidden />}
            {publishing ? 'Publishing…' : 'Publish article'}
          </button>
          <button type="button" className={buttonSecondary} onClick={() => reset(true)} disabled={publishing}>
            Choose another file
          </button>
          <p className="text-xs text-slate-500" aria-live="polite">
            {publishing && (draft.message ?? 'Starting')}
          </p>
        </div>
      </form>

      {draft.similar.length > 0 && (
        <Notice tone="warning">
          <p className="font-semibold">This looks a lot like an article you already have</p>
          <ul className="mt-1 space-y-0.5 text-xs">
            {draft.similar.map((article) => (
              <li key={article.id}>
                <ExistingArticleLink article={article} /> in {article.category} ({Math.round(article.score * 100)}% the same)
              </li>
            ))}
          </ul>
        </Notice>
      )}
      {draft.warnings.length > 0 && (
        <Notice tone="warning">
          <ul className="space-y-0.5">
            {draft.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </Notice>
      )}

      <section aria-labelledby="upload-preview-title" className={`${cardClass} min-w-0 px-5 py-6 sm:px-8 sm:py-8`}>
        <p className="mb-2 text-xs font-semibold text-[#1976D2]">Preview</p>
        <h2 id="upload-preview-title" className="mb-6 border-b border-slate-100 pb-6 text-2xl font-extrabold tracking-tight text-slate-900">
          {title.trim() || 'Untitled article'}
        </h2>
        <div className="max-w-3xl"><DraftBody draft={draft} knownArticleIds={knownArticleIds} /></div>
      </section>
    </div>
  );
}
