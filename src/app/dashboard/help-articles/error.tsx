'use client';

import Link from 'next/link';
import { AlertTriangle, RefreshCw } from 'lucide-react';
import { StateMessage } from '@/modules/help-articles/components/StateMessage';
import { buttonPrimary, buttonSecondary, cardClass, containerClass, pageClass } from '@/modules/help-articles/components/ui';

export default function HelpArticlesError({ error, unstable_retry }: { error: Error & { digest?: string }; unstable_retry: () => void }) {
  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <div className={cardClass}>
          <StateMessage
            icon={AlertTriangle}
            tone="error"
            title="Help articles could not be loaded"
            description={<>Something went wrong while loading this page.{error.digest ? <> Reference: <code className="text-xs">{error.digest}</code></> : null}</>}
            action={
              <>
                <button type="button" onClick={() => unstable_retry()} className={buttonPrimary}>
                  <RefreshCw className="h-4 w-4" aria-hidden />
                  Try again
                </button>
                <Link href="/dashboard/help-articles" className={buttonSecondary}>
                  Back to Help Articles
                </Link>
              </>
            }
          />
        </div>
      </div>
    </div>
  );
}
