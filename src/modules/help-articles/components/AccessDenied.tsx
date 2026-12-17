import Link from 'next/link';
import { ShieldAlert } from 'lucide-react';
import { HELP_ARTICLES_BASE_PATH } from '@/shared/help-articles/links';
import { StateMessage } from './StateMessage';
import { buttonSecondary, cardClass, containerClass, pageClass } from './ui';

export function AccessDenied() {
  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <div className={cardClass}>
          <StateMessage
            icon={ShieldAlert}
            title="You don't have access to manage articles"
            description="Editing help articles is limited to approved editors. Ask a portal administrator if you need access."
            action={<Link href={HELP_ARTICLES_BASE_PATH} className={buttonSecondary}>Back to Help Articles</Link>}
          />
        </div>
      </div>
    </div>
  );
}
