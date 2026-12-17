import Link from 'next/link';
import { FileQuestion } from 'lucide-react';
import { StateMessage } from '@/modules/help-articles/components/StateMessage';
import { buttonSecondary, cardClass, containerClass, pageClass } from '@/modules/help-articles/components/ui';

export default function HelpArticleNotFound() {
  return (
    <div className={pageClass}>
      <div className={containerClass}>
        <div className={cardClass}>
          <StateMessage
            icon={FileQuestion}
            title="Article not found"
            description="This article does not exist or has been removed. Search or browse the help articles instead."
            action={<Link href="/dashboard/help-articles" className={buttonSecondary}>Browse Help Articles</Link>}
          />
        </div>
      </div>
    </div>
  );
}
