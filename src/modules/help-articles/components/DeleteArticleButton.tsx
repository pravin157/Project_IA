'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { Loader2, Trash2 } from 'lucide-react';
import { deleteUploadedArticle } from '@/api/help-articles/uploadApi';
import { HELP_ARTICLES_BASE_PATH } from '@/shared/help-articles/links';
import { buttonSmall } from './ui';

/** Only for articles uploaded in the portal. */
export function DeleteArticleButton({ articleId, title }: { articleId: string; title: string }) {
  const router = useRouter();
  const [deleting, setDeleting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const remove = async () => {
    if (!window.confirm(`Delete “${title}”? It will be removed from Help Articles and search for everyone.`)) return;
    setDeleting(true);
    setError(null);
    const result = await deleteUploadedArticle(articleId);
    // Someone else may have deleted it already: the result is what was asked for.
    if (result.ok || result.error.code === 'NOT_FOUND') {
      router.push(HELP_ARTICLES_BASE_PATH);
      router.refresh();
      return;
    }
    setDeleting(false);
    setError(result.error.message);
  };

  return (
    <>
      <button type="button" onClick={() => void remove()} disabled={deleting} className={`${buttonSmall} text-rose-700! hover:bg-rose-50!`}>
        {deleting ? <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden /> : <Trash2 className="h-3.5 w-3.5" aria-hidden />}
        {deleting ? 'Deleting…' : 'Delete article'}
      </button>
      {error && (
        <p role="alert" className="w-full text-xs text-rose-700">
          {error}
        </p>
      )}
    </>
  );
}
